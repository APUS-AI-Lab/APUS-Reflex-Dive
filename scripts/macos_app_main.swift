// Native macOS Menu Bar Popover Shell for APUS Reflex Dive.app
// - Crisp vector monochrome NSImage template icon (adapts automatically to light/dark Menu Bar)
// - Native NSPopover (384x548) with NSVisualEffectView vibrancy + transparent WKWebView
// - Zero Electron bloat; authenticates loopback UI backend with per-launch random token

import AppKit
import CoreGraphics
import Darwin
import Foundation
import Security
import WebKit

func currentAdHocCodeHash() -> Data? {
    var code: SecCode?
    guard SecCodeCopySelf([], &code) == errSecSuccess, let code else { return nil }
    var staticCode: SecStaticCode?
    guard SecCodeCopyStaticCode(code, [], &staticCode) == errSecSuccess, let staticCode else { return nil }
    var signingInfo: CFDictionary?
    let flags = SecCSFlags(rawValue: kSecCSSigningInformation)
    let adHocSignatureFlag: UInt32 = 0x0002 // kSecCodeSignatureAdhoc in CSCommon.h
    guard SecCodeCopySigningInformation(staticCode, flags, &signingInfo) == errSecSuccess,
          let info = signingInfo as? [String: Any],
          let signatureFlags = info[kSecCodeInfoFlags as String] as? UInt32,
          signatureFlags & adHocSignatureFlag != 0 else { return nil }
    return info[kSecCodeInfoUnique as String] as? Data
}

func shouldOfferScreenRecordingSetup(
    codeHash: Data?, defaults: UserDefaults, hasAccess: () -> Bool
) -> Bool {
    let key = "ScreenRecordingSetupCodeHash"
    guard let codeHash, defaults.data(forKey: key) != codeHash else { return false }
    defaults.set(codeHash, forKey: key)
    return !hasAccess()
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var openingTarget: (id: Int, pid: Int)?
    var pythonPath: String?
    let resDirPath: String
    let port: Int
    let token: String

    var statusItem: NSStatusItem!
    var popover: NSPopover!
    var webView: WKWebView!
    var contextMenu: NSMenu!
    var backendProcess: Process?
    var sigtermSource: DispatchSourceSignal?
    var setupWindow: NSWindow?
    var setupStatusLabel: NSTextField?

    init(pythonPath: String?, resDirPath: String, port: Int, token: String) {
        self.pythonPath = pythonPath
        self.resDirPath = resDirPath
        self.port = port
        self.token = token
        super.init()
    }

    func makeTemplateIcon() -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: false) { _ in
            NSColor.black.setStroke()
            NSColor.black.setFill()

            // Outer radar ring
            let ring = NSBezierPath(ovalIn: NSRect(x: 1.8, y: 1.8, width: 14.4, height: 14.4))
            ring.lineWidth = 1.5
            ring.stroke()

            // Crisp reflex dive bolt inside ring
            let bolt = NSBezierPath()
            bolt.move(to: NSPoint(x: 9.8, y: 13.8))
            bolt.line(to: NSPoint(x: 5.8, y: 8.6))
            bolt.line(to: NSPoint(x: 8.8, y: 8.6))
            bolt.line(to: NSPoint(x: 8.0, y: 4.2))
            bolt.line(to: NSPoint(x: 12.2, y: 9.4))
            bolt.line(to: NSPoint(x: 9.2, y: 9.4))
            bolt.close()
            bolt.fill()
            return true
        }
        img.isTemplate = true
        return img
    }

    func startBackend(using python: String) {
        var env = bundledPythonEnvironment(source: resDirPath, pythonPath: python)
        env["REFLEXDIVE_MACOS_INSTALLATION_ID"] = bundleInstallationID()
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: python)
        proc.arguments = [
            "-B", "-P", "-m", "reflexdive", "ui",
            "--port", String(port),
            "--token", token,
            "--no-browser"
        ]
        proc.environment = env
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
            backendProcess = proc
        } catch {
            NSLog("APUS Reflex Dive backend start failed: \(error)")
        }
    }

    func waitForBackend(timeout: TimeInterval = 6.0) {
        let deadline = Date().addingTimeInterval(timeout)
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/status?token=\(token)") else { return }
        while Date() < deadline {
            var req = URLRequest(url: url)
            req.timeoutInterval = 0.25
            let sem = DispatchSemaphore(value: 0)
            var ok = false
            URLSession.shared.dataTask(with: req) { _, resp, _ in
                if let http = resp as? HTTPURLResponse, http.statusCode == 200 { ok = true }
                sem.signal()
            }.resume()
            _ = sem.wait(timeout: .now() + 0.3)
            if ok { return }
            Thread.sleep(forTimeInterval: 0.1)
        }
    }

    func showFirstRunBootstrapAndLaunch() {
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 400, height: 176),
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        win.title = "APUS Reflex Dive"
        win.appearance = NSAppearance(named: .aqua)
        win.isReleasedWhenClosed = false
        win.center()

        let content = NSView(frame: win.contentView!.bounds)
        content.wantsLayer = true
        content.layer?.backgroundColor = NSColor.white.cgColor

        let titleLbl = NSTextField(labelWithString: "正在首次初始化 APUS Reflex Dive")
        titleLbl.font = NSFont.systemFont(ofSize: 15, weight: .semibold)
        titleLbl.textColor = NSColor(calibratedWhite: 0.11, alpha: 1.0)
        titleLbl.frame = NSRect(x: 24, y: 122, width: 352, height: 24)
        content.addSubview(titleLbl)

        let subLbl = NSTextField(labelWithString: "正在自动准备轻量 Python 感知运行时（仅首次需要，约 15–30 秒；离线语音可在 App 内按需安装）...")
        subLbl.font = NSFont.systemFont(ofSize: 12)
        subLbl.textColor = NSColor(calibratedWhite: 0.38, alpha: 1.0)
        subLbl.lineBreakMode = .byWordWrapping
        subLbl.maximumNumberOfLines = 2
        subLbl.frame = NSRect(x: 24, y: 80, width: 352, height: 36)
        content.addSubview(subLbl)
        self.setupStatusLabel = subLbl

        let bar = NSProgressIndicator(frame: NSRect(x: 24, y: 44, width: 352, height: 16))
        bar.style = .bar
        bar.isIndeterminate = true
        bar.startAnimation(nil)
        content.addSubview(bar)

        win.contentView = content
        self.setupWindow = win
        NSApp.activate(ignoringOtherApps: true)
        win.makeKeyAndOrderFront(nil)

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            let result = runFirstTimeBootstrap(resDir: URL(fileURLWithPath: self.resDirPath)) { msg in
                DispatchQueue.main.async {
                    self.setupStatusLabel?.stringValue = msg
                }
            }
            DispatchQueue.main.async {
                self.setupWindow?.close()
                self.setupWindow = nil
                switch result {
                case .success(let py):
                    self.pythonPath = py
                    self.finishLaunchingUI(with: py)
                case .failure(let err):
                    let alert = NSAlert()
                    alert.messageText = "APUS Reflex Dive 初始化未完成"
                    alert.informativeText = "\(err.localizedDescription)\n\n你也可以检查网络后重开应用，或重新下载完整版 APUS Reflex Dive 安装包。"
                    alert.alertStyle = .warning
                    alert.addButton(withTitle: "退出")
                    alert.runModal()
                    NSApp.terminate(nil)
                }
            }
        }
    }

    // A menu-bar accessory has no storyboard Edit menu. Nil targets let AppKit
    // route the shortcuts to the first responder, including WebKit text fields.
    private func installEditingCommands() {
        let menu = NSMenu()
        let application = menu.addItem(withTitle: "APUS Reflex Dive", action: nil, keyEquivalent: "")
        application.submenu = NSMenu(title: application.title)
        let edit = NSMenu(title: "Edit")
        menu.addItem(withTitle: edit.title, action: nil, keyEquivalent: "").submenu = edit
        edit.addItem(withTitle: "Undo", action: NSSelectorFromString("undo:"), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Redo", action: NSSelectorFromString("redo:"), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = menu
    }

    func finishLaunchingUI(with python: String) {
        startBackend(using: python)
        waitForBackend()

        // Status Bar Item with crisp monochrome vector template icon
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let btn = statusItem.button {
            btn.image = makeTemplateIcon()
            btn.toolTip = "APUS Reflex Dive"
            btn.action = #selector(handleStatusClick(_:))
            btn.target = self
            btn.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }

        // Right-click quick menu
        contextMenu = NSMenu()
        contextMenu.addItem(withTitle: "Open Control Center", action: #selector(openPopover(_:)), keyEquivalent: "")
        contextMenu.addItem(withTitle: "Open Studio in Browser", action: #selector(openInBrowser(_:)), keyEquivalent: "")
        let adHocCodeHash = currentAdHocCodeHash()
        if adHocCodeHash != nil {
            let isChinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
            let screenTitle = isChinese ? "设置录屏授权…" : "Set Up Screen Recording…"
            contextMenu.addItem(withTitle: screenTitle, action: #selector(setUpScreenRecording(_:)), keyEquivalent: "")
            let axTitle = isChinese ? "设置辅助功能授权…" : "Set Up Accessibility…"
            contextMenu.addItem(withTitle: axTitle, action: #selector(setUpAccessibility(_:)), keyEquivalent: "")
        }
        contextMenu.addItem(NSMenuItem.separator())
        contextMenu.addItem(withTitle: "Restart APUS Reflex Dive", action: #selector(restartApp(_:)), keyEquivalent: "")
        contextMenu.addItem(withTitle: "Quit APUS Reflex Dive", action: #selector(quitApp(_:)), keyEquivalent: "q")
        for item in contextMenu.items { item.target = self }

        // Native Apple Light Popover hosting clean vibrancy + WKWebView
        let width: CGFloat = 384
        let height: CGFloat = 548

        let vc = NSViewController()
        let blur = NSVisualEffectView(frame: NSRect(x: 0, y: 0, width: width, height: height))
        blur.material = .popover
        blur.blendingMode = .behindWindow
        blur.state = .active
        blur.appearance = NSAppearance(named: .aqua)

        let cfg = WKWebViewConfiguration()
        webView = WKWebView(frame: blur.bounds, configuration: cfg)
        webView.navigationDelegate = self
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")
        blur.addSubview(webView)
        vc.view = blur

        popover = NSPopover()
        popover.contentSize = NSSize(width: width, height: height)
        popover.behavior = .transient
        popover.animates = true
        popover.appearance = NSAppearance(named: .aqua)
        popover.contentViewController = vc

        if let url = URL(string: "http://127.0.0.1:\(port)/?token=\(token)&mode=popover") {
            webView.load(URLRequest(url: url))
        }

        // Automatically reveal the Menu Bar Popover on launch so the user gets immediate visual feedback
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            guard let self else { return }
            self.openPopover(nil)
            if shouldOfferScreenRecordingSetup(
                codeHash: adHocCodeHash, defaults: .standard, hasAccess: CGPreflightScreenCaptureAccess
            ) {
                self.setUpScreenRecording(nil)
            }
        }
    }

    @objc func setUpScreenRecording(_ sender: Any?) {
        guard let settings = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"),
              let bundleID = Bundle.main.bundleIdentifier else { return }
        if CGPreflightScreenCaptureAccess() {
            NSWorkspace.shared.open(settings)
            return
        }

        let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
        let alert = NSAlert()
        alert.messageText = chinese ? "为当前版本设置录屏授权" : "Set up Screen Recording for this build"
        alert.informativeText = chinese
            ? "当前版本没有生效的录屏授权。继续会清除 APUS Reflex Dive 的旧录屏记录。请在 macOS 中允许当前版本录屏，再按系统提示重新打开应用。"
            : "This build needs Screen Recording access. Continue to clear the app’s previous entry, then allow this build in macOS and reopen it when prompted."
        alert.addButton(withTitle: chinese ? "重新申请授权" : "Request Access Again")
        alert.addButton(withTitle: chinese ? "稍后" : "Later")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }

        let reset = Process()
        reset.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
        reset.arguments = ["reset", "ScreenCapture", bundleID]
        do {
            try reset.run()
            reset.waitUntilExit()
            if reset.terminationStatus == 0 {
                if !CGRequestScreenCaptureAccess() {
                    NSWorkspace.shared.open(settings)
                }
                return
            }
        } catch {
            NSLog("Could not reset Screen Recording access: \(error)")
        }

        let failure = NSAlert()
        failure.messageText = chinese ? "系统未能清除旧录屏记录" : "macOS could not clear the old Screen Recording entry"
        failure.informativeText = chinese
            ? "请在系统设置中移除 APUS Reflex Dive，再添加当前版本并开启录屏授权。"
            : "Remove APUS Reflex Dive in System Settings, then add this copy and enable Screen Recording."
        failure.addButton(withTitle: chinese ? "打开系统设置" : "Open System Settings")
        failure.addButton(withTitle: chinese ? "稍后" : "Later")
        if failure.runModal() == .alertFirstButtonReturn {
            NSWorkspace.shared.open(settings)
        }
    }

    @objc func setUpAccessibility(_ sender: Any?) {
        guard let settings = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"),
              let bundleID = Bundle.main.bundleIdentifier else { return }
        if AXIsProcessTrusted() {
            NSWorkspace.shared.open(settings)
            return
        }

        let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
        let alert = NSAlert()
        alert.messageText = chinese ? "为当前版本设置辅助功能授权" : "Set up Accessibility for this build"
        alert.informativeText = chinese
            ? "当前版本没有生效的辅助功能授权。若系统设置里已有旧版本开关，继续会清除 APUS Reflex Dive 的旧辅助功能记录并重新引导授权。"
            : "This build does not have active Accessibility access. Continue to clear any stale APUS Reflex Dive entry and re-authorize this build."
        alert.addButton(withTitle: chinese ? "重新申请授权" : "Request Access Again")
        alert.addButton(withTitle: chinese ? "稍后" : "Later")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }

        let reset = Process()
        reset.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
        reset.arguments = ["reset", "Accessibility", bundleID]
        do {
            try reset.run()
            reset.waitUntilExit()
            if reset.terminationStatus == 0 {
                let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
                _ = AXIsProcessTrustedWithOptions(options)
                NSWorkspace.shared.open(settings)
                return
            }
        } catch {
            NSLog("Could not reset Accessibility access: \(error)")
        }

        let failure = NSAlert()
        failure.messageText = chinese ? "系统未能清除旧辅助功能记录" : "macOS could not clear the old Accessibility entry"
        failure.informativeText = chinese
            ? "请在系统设置 → 隐私与安全性 → 辅助功能中点「-」移除 APUS Reflex Dive，再添加当前版本并开启开关。"
            : "Remove APUS Reflex Dive with '-' in System Settings -> Privacy & Security -> Accessibility, then re-add this build."
        failure.addButton(withTitle: chinese ? "打开系统设置" : "Open System Settings")
        failure.addButton(withTitle: chinese ? "稍后" : "Later")
        if failure.runModal() == .alertFirstButtonReturn {
            NSWorkspace.shared.open(settings)
        }
    }

    func installTerminationSignalHandler() {
        signal(SIGTERM, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        src.setEventHandler { [weak self] in
            self?.stopBackend()
            NSApp.terminate(nil)
        }
        src.resume()
        sigtermSource = src
    }

    func stopBackend() {
        if let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        installTerminationSignalHandler()
        installEditingCommands()
        if let py = pythonPath {
            finishLaunchingUI(with: py)
        } else {
            showFirstRunBootstrapAndLaunch()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openPopover(nil)
        return true
    }

    @objc func handleStatusClick(_ sender: AnyObject?) {
        if let event = NSApp.currentEvent, event.type == .rightMouseUp {
            statusItem.menu = contextMenu
            statusItem.button?.performClick(nil)
            statusItem.menu = nil
            return
        }
        togglePopover(sender)
    }

    // Read the front application's first normal window BEFORE activating our own
    // popover. Never fall through to another document behind a small panel.
    private func frontWindowBeforeOpening() -> (id: Int, pid: Int)? {
        guard let app = NSWorkspace.shared.frontmostApplication,
              app.processIdentifier != ProcessInfo.processInfo.processIdentifier,
              app.activationPolicy == .regular,
              !["ai.apus.reflexdive", "com.apple.systempreferences"].contains(app.bundleIdentifier ?? ""),
              let windows = CGWindowListCopyWindowInfo(
                 [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
              ) as? [[String: Any]] else { return nil }
        let pid = Int(app.processIdentifier)
        for row in windows {
            guard row[kCGWindowOwnerPID as String] as? Int == pid,
                  row[kCGWindowLayer as String] as? Int == 0,
                  (row[kCGWindowAlpha as String] as? Double ?? 1) > 0 else { continue }
            guard let id = row[kCGWindowNumber as String] as? Int,
                  let bounds = row[kCGWindowBounds as String] as? [String: NSNumber],
                  let w = bounds["Width"], let h = bounds["Height"],
                  w.doubleValue >= 80, h.doubleValue >= 80 else { return nil }
            return (id, pid)
        }
        return nil
    }

    private func deliverOpeningTarget() {
        guard let target = openingTarget, !webView.isLoading,
              let url = webView.url, url.scheme == "http", url.host == "127.0.0.1",
              url.port == port, url.path == "/" else { return }
        openingTarget = nil
        webView.evaluateJavaScript("void window.reflexDiveDidOpen?.(\(target.id), \(target.pid))")
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        deliverOpeningTarget()
    }

    @objc func togglePopover(_ sender: AnyObject?) {
        guard let btn = statusItem.button else { return }
        if popover.isShown {
            popover.performClose(sender)
        } else {
            openingTarget = frontWindowBeforeOpening() ?? (0, 0)
            deliverOpeningTarget()
            NSApp.activate(ignoringOtherApps: true)
            popover.show(relativeTo: btn.bounds, of: btn, preferredEdge: .minY)
        }
    }

    @objc func openPopover(_ sender: AnyObject?) {
        if !popover.isShown { togglePopover(sender) }
    }

    @objc func openInBrowser(_ sender: AnyObject?) {
        if let url = URL(string: "http://127.0.0.1:\(port)/?token=\(token)") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc func restartApp(_ sender: AnyObject?) {
        stopBackend()
        let relaunch = Process()
        relaunch.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        relaunch.arguments = ["-n", Bundle.main.bundleURL.path]
        try? relaunch.run()
        NSApp.terminate(sender)
    }

    @objc func quitApp(_ sender: AnyObject?) {
        NSApp.terminate(sender)
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopBackend()
    }
}

func bundleInstallationID() -> String {
    let bundleURL = Bundle.main.bundleURL.resolvingSymlinksInPath()
    var info = stat()
    guard lstat(bundleURL.path, &info) == 0 else {
        return UUID().uuidString
    }
    // A new copy has a different file identity even when the version and creation date are preserved.
    let birth = info.st_birthtimespec
    return "\(info.st_ino)-\(birth.tv_sec)-\(birth.tv_nsec)"
}

// Finder supplies a minimal PATH. Discover and run CLIs with the same search
// order, without evaluating shell profiles or inheriting relative directories.
func commandSearchPath(environment: [String: String], home: URL) -> String {
    var paths = (environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin")
        .split(separator: ":").map(String.init).filter { $0.hasPrefix("/") }
    paths.append(home.appendingPathComponent(".local/bin").path)
    if let bin = environment["NVM_BIN"], bin.hasPrefix("/") {
        paths.append(bin)
    } else {
        let nvm = home.appendingPathComponent(".nvm")
        let root = nvm.appendingPathComponent("versions/node")
        let alias = (try? String(contentsOf: nvm.appendingPathComponent("alias/default"), encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "v"))
        let versions = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
        let bins = versions.filter { version in
            guard version.range(of: #"^v[0-9]+\.[0-9]+\.[0-9]+$"#, options: .regularExpression) != nil else { return false }
            if let alias = alias, !alias.isEmpty {
                return version == "v" + alias || version.hasPrefix("v" + alias + ".")
            }
            return versions.count == 1
        }.sorted { $0.compare($1, options: .numeric) == .orderedDescending }
        if let version = bins.first {
            let nodeBin = root.appendingPathComponent(version).appendingPathComponent("bin")
            if FileManager.default.isExecutableFile(atPath: nodeBin.appendingPathComponent("node").path) {
                paths.append(nodeBin.path)
            }
        }
    }
    paths += ["/opt/homebrew/bin", "/usr/local/bin", home.appendingPathComponent(".cargo/bin").path]
    var seen = Set<String>()
    return paths.filter { seen.insert($0).inserted }.joined(separator: ":")
}

// Child recipes must also leave the signed application read-only.
func bundledPythonEnvironment(source: String, pythonPath: String? = nil) -> [String: String] {
    var env = ProcessInfo.processInfo.environment
    let home = effectiveHomeDir()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONSAFEPATH"] = "1"
    env["PATH"] = commandSearchPath(environment: env, home: home)
    env["REFLEXDIVE_APP_BUNDLE"] = Bundle.main.bundleURL.path

    var pyPaths = [source]
    if let py = pythonPath,
       let runtimeRoot = bundledRuntimeRoot(),
       isBundledPython(py, runtimeRoot: runtimeRoot) {
        env["REFLEXDIVE_BUNDLED_RUNTIME"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env.removeValue(forKey: "PYTHONHOME")
        env.removeValue(forKey: "VIRTUAL_ENV")
        let extrasTag = bundledPythonVersionTag(runtimeRoot: runtimeRoot)
        let extrasDir = home
            .appendingPathComponent(".local/share/apus-reflex-dive/extras")
            .appendingPathComponent(extrasTag).path
        pyPaths.append(extrasDir)
    } else {
        env.removeValue(forKey: "REFLEXDIVE_BUNDLED_RUNTIME")
    }
    if let existing = env["PYTHONPATH"], !existing.isEmpty {
        pyPaths.append(existing)
    }
    env["PYTHONPATH"] = pyPaths.joined(separator: ":")
    return env
}

func effectiveHomeDir() -> URL {
    if let envHome = ProcessInfo.processInfo.environment["HOME"], !envHome.isEmpty {
        return URL(fileURLWithPath: envHome)
    }
    return FileManager.default.homeDirectoryForCurrentUser
}

func bundledRuntimeRoot() -> URL? {
    guard let resources = Bundle.main.resourceURL else { return nil }
    let runtime = resources.appendingPathComponent("runtime")
    let py = runtime.appendingPathComponent("bin/python3").path
    return FileManager.default.isExecutableFile(atPath: py) ? runtime : nil
}

func bundledPythonVersionTag(runtimeRoot: URL) -> String {
    let libDir = runtimeRoot.appendingPathComponent("lib")
    if let entries = try? FileManager.default.contentsOfDirectory(atPath: libDir.path) {
        for entry in entries.sorted().reversed() where entry.hasPrefix("python3.") {
            return "py" + entry.dropFirst("python".count)
        }
    }
    return "py3.13"
}

func isBundledPython(_ pythonPath: String, runtimeRoot: URL?) -> Bool {
    guard let runtimeRoot = runtimeRoot else { return false }
    let expected = runtimeRoot.appendingPathComponent("bin/python3").standardizedFileURL.path
    return URL(fileURLWithPath: pythonPath).standardizedFileURL.path == expected
}

func resolvePython(resDir: URL) -> String? {
    let fm = FileManager.default
    let home = effectiveHomeDir()
    let env = ProcessInfo.processInfo.environment
    let skipDev = env["REFLEXDIVE_SKIP_DEV_VENV"] == "1"
    let bundleParent = Bundle.main.bundleURL.deletingLastPathComponent()
    let repoParent = bundleParent.deletingLastPathComponent()

    if let explicit = env["REFLEXDIVE_PYTHON"], !explicit.isEmpty, fm.isExecutableFile(atPath: explicit) {
        return explicit
    }
    if let runtimeRoot = bundledRuntimeRoot() {
        return runtimeRoot.appendingPathComponent("bin/python3").path
    }
    var candidates: [String] = [
        resDir.appendingPathComponent(".venv/bin/python").path,
        home.appendingPathComponent(".local/share/apus-reflex-dive/.venv/bin/python").path
    ]
    if !skipDev {
        candidates.append(bundleParent.appendingPathComponent(".venv/bin/python").path)
        candidates.append(repoParent.appendingPathComponent(".venv/bin/python").path)
        for linkPath in [
            home.appendingPathComponent(".local/bin/rdive").path,
            "/usr/local/bin/rdive",
            "/opt/homebrew/bin/rdive"
        ] {
            if let resolved = try? fm.destinationOfSymbolicLink(atPath: linkPath) {
                let siblingPy = URL(fileURLWithPath: resolved).deletingLastPathComponent().appendingPathComponent("python").path
                candidates.append(siblingPy)
            }
        }
    }
    for path in candidates where !path.isEmpty {
        let siblingCli = URL(fileURLWithPath: path).deletingLastPathComponent().appendingPathComponent("rdive").path
        if fm.isExecutableFile(atPath: path) && fm.isExecutableFile(atPath: siblingCli) {
            return path
        }
    }
    return nil
}

struct BootstrapError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

func runFirstTimeBootstrap(resDir: URL, onStatus: @escaping (String) -> Void) -> Result<String, Error> {
    let fm = FileManager.default
    let home = effectiveHomeDir()
    let installRoot = home.appendingPathComponent(".local/share/apus-reflex-dive")
    let pyPath = installRoot.appendingPathComponent(".venv/bin/python").path

    onStatus("步骤 1/3：正在准备 APUS Reflex Dive 运行环境...")
    let installer = resDir.appendingPathComponent("scripts/install.sh").path
    onStatus("步骤 2/3：正在通过 uv 安装本地 Python 运行环境...")
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: "/bin/bash")
    proc.arguments = [installer, "--from-bundle"]
    var env = ProcessInfo.processInfo.environment
    let defaultPath = "\(home.path)/.local/bin:\(home.path)/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    if let cur = env["PATH"], !cur.isEmpty {
        env["PATH"] = "\(defaultPath):\(cur)"
    } else {
        env["PATH"] = defaultPath
    }
    proc.environment = env

    let pipe = Pipe()
    proc.standardOutput = pipe
    proc.standardError = pipe
    do {
        try proc.run()
    } catch {
        return .failure(BootstrapError(message: "启动初始化脚本失败：\(error.localizedDescription)"))
    }

    // Drain while the installer runs so verbose dependency output cannot fill the pipe.
    let outData = pipe.fileHandleForReading.readDataToEndOfFile()
    proc.waitUntilExit()
    let outText = String(data: outData, encoding: .utf8) ?? ""

    if proc.terminationStatus != 0 || !fm.isExecutableFile(atPath: pyPath) {
        let tail = outText.split(separator: "\n").suffix(6).joined(separator: "\n")
        return .failure(BootstrapError(message: "自动安装退出码 \(proc.terminationStatus)。\n\(tail)"))
    }

    onStatus("步骤 3/3：初始化完成，正在打开菜单栏控制中心...")
    return .success(pyPath)
}

func randomPort() -> Int {
    if let raw = ProcessInfo.processInfo.environment["REFLEXDIVE_PORT"], let p = Int(raw), p > 1024 {
        return p
    }
    return Int.random(in: 18700...28700)
}

func randomToken() -> String {
    if let tok = ProcessInfo.processInfo.environment["REFLEXDIVE_TOKEN"], !tok.isEmpty {
        return tok
    }
    return UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
}

let bundle = Bundle.main
let resDir = bundle.resourceURL!.appendingPathComponent("app")
let pythonPath = resolvePython(resDir: resDir)

let args = Array(CommandLine.arguments.dropFirst())
if args.first == "--cli" {
    guard let py = pythonPath else {
        fputs("APUS Reflex Dive runtime not installed yet. Launch APUS Reflex Dive.app once to auto-initialize.\n", stderr)
        exit(1)
    }
    let env = bundledPythonEnvironment(source: resDir.path, pythonPath: py)
    let child = Process()
    child.executableURL = URL(fileURLWithPath: py)
    // Keep the signed resources immutable and a stale working directory off sys.path.
    child.arguments = ["-B", "-P", "-m", "reflexdive"] + Array(args.dropFirst())
    child.environment = env
    try child.run()
    child.waitUntilExit()
    exit(child.terminationStatus)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = AppDelegate(
    pythonPath: pythonPath,
    resDirPath: resDir.path,
    port: randomPort(),
    token: randomToken()
)
app.delegate = delegate
app.run()
