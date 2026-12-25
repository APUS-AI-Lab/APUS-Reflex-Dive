// 窗口坐标取自 Window Server。只在标题栏带着真实窗口移动并在左屏松手后采集。
import AppKit
import WebKit
import ScreenCaptureKit
import CoreImage

struct Target: Equatable {
    let id: CGWindowID
    let pid: pid_t
}

struct VisibleWindow {
    let target: Target
    let bounds: CGRect

    static func at(_ point: CGPoint) -> [VisibleWindow] {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        let rows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
        return rows.compactMap { row in
            guard row[kCGWindowLayer as String] as? Int == 0,
                  let id = row[kCGWindowNumber as String] as? CGWindowID,
                  let pid = row[kCGWindowOwnerPID as String] as? pid_t,
                  let raw = row[kCGWindowBounds as String] as? [String: Any],
                  let rect = CGRect(dictionaryRepresentation: raw as CFDictionary),
                  rect.contains(point) else { return nil }
            return VisibleWindow(target: Target(id: id, pid: pid), bounds: rect)
        }
    }
}

// 拖动标题栏时，鼠标与窗口原点近似同步移动。拖选网页文字或拖文件不会满足条件。
struct WindowDrag {
    let window: VisibleWindow
    let start: CGPoint
    var moved = false

    mutating func update(_ current: VisibleWindow, pointer: CGPoint) -> Bool {
        guard current.target == window.target, current.bounds.size == window.bounds.size else { return false }
        let dx = current.bounds.minX - window.bounds.minX
        let dy = current.bounds.minY - window.bounds.minY
        if hypot(dx,dy) >= 12 && hypot(pointer.x - start.x - dx, pointer.y - start.y - dy) < 34 {
            moved = true
        }
        return moved
    }
}

final class SelectedStream: NSObject, SCStreamDelegate, SCStreamOutput {
    let session: String
    let target: Target
    private let context = CIContext()
    private let queue = DispatchQueue(label: "apus.roulette.selected")
    // 只有采集队列读写此标记。换源时可丢弃尚未送到网页的旧帧。
    private var framePending = false
    private var stream: SCStream?
    private var firstTime: Double?
    private weak var host: Desktop?
    private var stopped = false

    init(_ target: Target, session: String, host: Desktop) {
        self.target = target
        self.session = session
        self.host = host
    }

    @MainActor func start() async {
        guard CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() else {
            fail("请在系统设置的“隐私与安全性”中允许启动演示的应用录制屏幕，重新启动后再拖入。")
            return
        }
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            guard !stopped else { return }
            guard let win = content.windows.first(where: {
                $0.windowID == target.id && $0.owningApplication?.processID == target.pid && $0.isOnScreen
            }) else {
                fail("窗口已关闭或已更换，请重新拖入。")
                return
            }
            let cfg = SCStreamConfiguration()
            let scale = 640 / max(win.frame.width, win.frame.height)
            cfg.width = max(2, Int(win.frame.width * scale / 2) * 2)
            cfg.height = max(2, Int(win.frame.height * scale / 2) * 2)
            cfg.showsCursor = false
            cfg.capturesAudio = false
            cfg.pixelFormat = kCVPixelFormatType_32BGRA
            cfg.minimumFrameInterval = CMTime(value: 1, timescale: 24)
            cfg.queueDepth = 3
            let filter = SCContentFilter(desktopIndependentWindow: win)
            let capture = SCStream(filter: filter, configuration: cfg, delegate: self)
            try capture.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
            stream = capture
            try await capture.startCapture()
            if stopped { try? await capture.stopCapture() }
        } catch {
            fail("系统未能启动单窗采集。请检查录屏权限，并保持播放窗口打开。")
        }
    }

    @MainActor func close() {
        stopped = true
        if let capture = stream {
            stream = nil
            capture.stopCapture(completionHandler: nil)
        }
    }

    func fail(_ reason: String) {
        DispatchQueue.main.async { [weak self] in
            guard let self, let host = self.host, host.active === self else { return }
            self.close()
            host.web.callAsyncJavaScript("return window.nativeError(session, reason)",
                arguments: ["session": self.session, "reason": reason], in: nil, in: .page) { _ in }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail("播放窗口已关闭或采集已停止。请重新拖入。")
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid, let buffer = sample.imageBuffer,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
              let metadata = attachments.first,
              let raw = metadata[SCStreamFrameInfo.status] as? Int,
              raw == SCFrameStatus.complete.rawValue,
              !framePending else { return }
        let stamp = sample.presentationTimeStamp.seconds
        if firstTime == nil { firstTime = stamp }
        let t = stamp - (firstTime ?? stamp)
        guard let jpeg = context.jpegRepresentation(of: CIImage(cvImageBuffer: buffer),
                  colorSpace: CGColorSpaceCreateDeviceRGB(), options: [:]) else { return }
        let encoded = jpeg.base64EncodedString()
        framePending = true
        DispatchQueue.main.async { [weak self] in
            guard let self, let host = self.host, host.active === self, !self.stopped else { return }
            host.web.callAsyncJavaScript("return window.nativeFrame(session,t,jpeg)",
                arguments: ["session": self.session, "t": t, "jpeg": encoded], in: nil, in: .page) { [weak self] _ in
                self?.queue.async { [weak self] in self?.framePending = false }
            }
        }
    }
}

@MainActor final class Desktop: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKUIDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var active: SelectedStream?
    private var drag: WindowDrag?
    private var pressed = false
    private var mouseMonitor: Any?
    private var releasePoll: (time: TimeInterval, point: CGPoint)?
    private var zone: CGRect = .zero
    private var pending: Target?
    private var location: URL!
    private let border = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                                 backing: .buffered, defer: false)

    func applicationDidFinishLaunching(_ note: Notification) {
        guard let line = readLine(), let url = URL(string: line), url.host == "127.0.0.1",
              url.scheme == "http", url.path == "/sim" else { NSApp.terminate(nil); return }
        location = url
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "roulette")
        let screen = NSScreen.main?.visibleFrame ?? CGRect(x:0, y:0, width:1280, height:800)
        let width = min(1440, screen.width * 0.88)
        let height = min(screen.height - 65, width * 0.375 + 235)
        let frame = CGRect(x: screen.midX - width/2, y: screen.midY - height/2, width: width, height: height)
        window = NSWindow(contentRect: frame, styleMask: [.titled,.closable,.miniaturizable,.resizable],
                          backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.title = "APUS Reflex Dive · 轮盘落点预测"
        window.minSize = NSSize(width: 820, height: 550)
        web = WKWebView(frame: CGRect(origin: .zero, size: frame.size), configuration: config)
        web.uiDelegate = self
        web.navigationDelegate = self
        window.contentView = web
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        border.isOpaque = false
        border.backgroundColor = .clear
        border.hasShadow = false
        border.ignoresMouseEvents = true
        border.level = .floating
        border.hidesOnDeactivate = false
        let overlay = NSView()
        overlay.wantsLayer = true
        overlay.layer?.borderWidth = 4
        overlay.layer?.cornerRadius = 12
        overlay.layer?.borderColor = NSColor.cyan.cgColor
        overlay.layer?.backgroundColor = NSColor.cyan.withAlphaComponent(0.08).cgColor
        border.contentView = overlay
        let label = NSTextField(labelWithString: "  松开鼠标，监控这个窗口  ")
        label.font = .boldSystemFont(ofSize: 17)
        label.backgroundColor = .cyan
        label.textColor = .black
        label.drawsBackground = true
        label.sizeToFit()
        label.setFrameOrigin(NSPoint(x: 12, y: 12))
        overlay.addSubview(label)
        // 只取鼠标左键按下和松开时的位置。松手后光标可能在下一次刷新前就移出了左屏。
        mouseMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .leftMouseUp]) {
            [weak self] event in
            guard let self, let point = event.cgEvent?.location, let primary = NSScreen.screens.first else { return }
            let down = event.type == .leftMouseDown
            guard down != self.pressed else { return }
            self.track(down: down, at: CGPoint(x: point.x, y: primary.frame.maxY - point.y))
        }
        let timer = Timer(timeInterval: 1.0/45, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        RunLoop.main.add(timer, forMode: .common)
        web.load(URLRequest(url: url))
    }

    private func tick() {
        let down = NSEvent.pressedMouseButtons & 1 != 0
        guard down || pressed else { return }
        // 部分窗口管理器不转发松手事件，短暂等待后使用首次检测到松手时的位置。
        if !down, mouseMonitor != nil, drag != nil {
            let now = ProcessInfo.processInfo.systemUptime
            guard let release = releasePoll else {
                releasePoll = (now, NSEvent.mouseLocation)
                return
            }
            if now - release.time >= 0.08 { track(down: false, at: release.point) }
            return
        }
        track(down: down, at: NSEvent.mouseLocation)
    }

    // 网页使用左上角原点，AppKit 使用左下角原点，外接显示器坐标可以为负数。
    private func track(down: Bool, at p: CGPoint) {
        defer { pressed = down; releasePoll = nil }
        guard !zone.isEmpty, window.isVisible, !window.isMiniaturized, window.isOnActiveSpace,
              let primary = NSScreen.screens.first else {
            drag = nil
            border.orderOut(nil)
            return
        }
        let point = CGPoint(x: p.x, y: primary.frame.maxY - p.y)
        if !pressed {
            // 播放窗口可能完全盖住演示。按下时只记录来源，拖开后再判断能否接收。
            guard let top = VisibleWindow.at(point).first,
                  top.target.pid != getpid(), top.bounds.width >= 80, top.bounds.height >= 80,
                  point.y - top.bounds.minY <= 100 else { return }
            drag = WindowDrag(window: top, start: point)
            return
        }
        guard var current = drag else { return }
        let windows = VisibleWindow.at(point)
        let frame = window.convertToScreen(web.convert(zone, to: nil))
        let moving = windows.first.map { current.update($0, pointer: point) } ?? false
        // 切换应用时，系统可能把同一应用的其他窗口也移到演示前面。
        // 仍须确认拖动来源在最前、左屏在松手点下方、演示在当前桌面可见。
        let receiver = Target(id: CGWindowID(window.windowNumber), pid: getpid())
        let underneath = windows.dropFirst()
        let direct = underneath.first?.target == receiver
        let match = moving && frame.contains(p) && window.occlusionState.contains(.visible)
            && underneath.contains { $0.target == receiver }
        if down {
            drag = current
            if match {
                border.setFrame(frame, display: true)
                if !border.isVisible { border.orderFrontRegardless() }
            } else if border.isVisible { border.orderOut(nil) }
            return
        }
        // 中间隔着其他窗口时，只接收本次拖动中已经亮出青框的落点。
        let confirmed = direct || border.isVisible
        drag = nil
        border.orderOut(nil)
        guard match && confirmed else { return }
        let target = current.window.target
        pending = target
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        web.callAsyncJavaScript("window.acceptWindow(id, pid)", arguments: ["id": target.id, "pid": target.pid],
                                in: nil, in: .page) { _ in }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              let data = message.body as? [String: Any], let op = data["op"] as? String else { return }
        if op == "area" {
            guard data["enabled"] as? Bool == true, let x = data["x"] as? CGFloat,
                  let y = data["y"] as? CGFloat, let w = data["w"] as? CGFloat, let h = data["h"] as? CGFloat,
                  let vw = data["viewport"] as? CGFloat, vw > 0 else { zone = .zero; return }
            let s = web.bounds.width / vw
            zone = CGRect(x: x*s, y: web.isFlipped ? y*s : web.bounds.height-(y+h)*s, width: w*s, height: h*s)
                .intersection(web.bounds)
            return
        }
        guard let session = data["session"] as? String else { return }
        if op == "stop", active?.session == session { active?.close(); active = nil }
        if op == "capture", let target = pending, data["window"] as? CGWindowID == target.id,
           data["pid"] as? pid_t == target.pid {
            pending = nil
            active?.close()
            let capture = SelectedStream(target, session: session, host: self)
            active = capture
            Task { await capture.start() }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url == location ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let picker = NSOpenPanel()
        picker.allowsMultipleSelection = false
        picker.canChooseDirectories = false
        picker.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? picker.urls : nil)
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) {
        if let mouseMonitor { NSEvent.removeMonitor(mouseMonitor) }
        active?.close()
    }
}

@main struct Runner {
    @MainActor static func main() {
        let app = NSApplication.shared
        let desktop = Desktop()
        app.setActivationPolicy(.regular)
        app.delegate = desktop
        withExtendedLifetime(desktop) { app.run() }
    }
}
