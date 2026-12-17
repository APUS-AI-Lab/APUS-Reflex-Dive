// Native macOS Menu Bar Popover Shell for APUS Reflex Dive.app
// - Crisp vector monochrome NSImage template icon (adapts automatically to light/dark Menu Bar)
// - Native NSPopover (440x650) with NSVisualEffectView vibrancy + transparent WKWebView
// - Zero Electron bloat; authenticates loopback UI backend with per-launch random token

import AppKit
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate {
    var pythonPath: String?
    let resDirPath: String
    let port: Int
    let token: String

    var statusItem: NSStatusItem!
    var popover: NSPopover!
    var webView: WKWebView!
    var contextMenu: NSMenu!
    var backendProcess: Process?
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
        var env = ProcessInfo.processInfo.environment
        if let cur = env["PYTHONPATH"], !cur.isEmpty {
            env["PYTHONPATH"] = "\(resDirPath):\(cur)"
        } else {
            env["PYTHONPATH"] = resDirPath
        }
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: python)
        proc.arguments = [
            "-m", "reflexdive", "ui",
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
                    alert.informativeText = "\(err.localizedDescription)\n\n你也可以检查网络后重开应用，或在 DMG 中双击 Install-CLI-and-Runtime.command 手动完成安装。"
                    alert.alertStyle = .warning
                    alert.addButton(withTitle: "退出")
                    alert.runModal()
                    NSApp.terminate(nil)
                }
            }
        }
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
        contextMenu.addItem(NSMenuItem.separator())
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
            self?.openPopover(nil)
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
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

    @objc func togglePopover(_ sender: AnyObject?) {
        guard let btn = statusItem.button else { return }
        if popover.isShown {
            popover.performClose(sender)
        } else {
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

    @objc func quitApp(_ sender: AnyObject?) {
        NSApp.terminate(sender)
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
    }
}

func effectiveHomeDir() -> URL {
    if let envHome = ProcessInfo.processInfo.environment["HOME"], !envHome.isEmpty {
        return URL(fileURLWithPath: envHome)
    }
    return FileManager.default.homeDirectoryForCurrentUser
}

func resolvePython(resDir: URL) -> String? {
    let fm = FileManager.default
    let home = effectiveHomeDir()
    let env = ProcessInfo.processInfo.environment
    let skipDev = env["REFLEXDIVE_SKIP_DEV_VENV"] == "1"
    let bundleParent = Bundle.main.bundleURL.deletingLastPathComponent()
    let repoParent = bundleParent.deletingLastPathComponent()

    var candidates: [String] = [
        env["REFLEXDIVE_PYTHON"] ?? "",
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
        if fm.isExecutableFile(atPath: path) { return path }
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

    do {
        onStatus("步骤 1/3：正在部署应用文件到 ~/.local/share/apus-reflex-dive ...")
        try fm.createDirectory(at: installRoot, withIntermediateDirectories: true)
        for item in ["reflexdive", "recipes", "scripts", "pyproject.toml", "README.md"] {
            let src = resDir.appendingPathComponent(item)
            guard fm.fileExists(atPath: src.path) else { continue }
            let dst = installRoot.appendingPathComponent(item)
            if fm.fileExists(atPath: dst.path) { try fm.removeItem(at: dst) }
            try fm.copyItem(at: src, to: dst)
        }
    } catch {
        return .failure(BootstrapError(message: "复制运行文件失败：\(error.localizedDescription)"))
    }

    onStatus("步骤 2/3：正在通过 uv 自动安装 Python 3.13 与本地语音运行时...")
    let installer = installRoot.appendingPathComponent("scripts/install.sh").path
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: "/bin/bash")
    proc.arguments = [installer, "--dir", installRoot.path, "--backend", "auto"]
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
        proc.waitUntilExit()
    } catch {
        return .failure(BootstrapError(message: "启动初始化脚本失败：\(error.localizedDescription)"))
    }

    let outData = pipe.fileHandleForReading.readDataToEndOfFile()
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
    var env = ProcessInfo.processInfo.environment
    env["PYTHONPATH"] = resDir.path + ((env["PYTHONPATH"].map { ":\($0)" }) ?? "")
    let child = Process()
    child.executableURL = URL(fileURLWithPath: py)
    child.arguments = ["-m", "reflexdive"] + Array(args.dropFirst())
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
