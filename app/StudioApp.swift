import Cocoa
import WebKit

/// 懒大王视频工作台 —— macOS 原生外壳
/// 负责：开窗口、起后端服务、等端口就绪、加载页面、退出时清理子进程
final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    var server: Process?
    var port: Int = 8765

    // MARK: - 菜单（没有它，⌘V / ⌘C / ⌘A 全部失效）
    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 懒大王视频工作台",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 懒大王视频工作台",
                        action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "编辑")
        edit.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(NSMenuItem.separator())
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let winItem = NSMenuItem()
        main.addItem(winItem)
        let winMenu = NSMenu(title: "窗口")
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "关闭", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = winMenu

        NSApp.mainMenu = main
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        port = Self.freePort()
        buildWindow()
        startServer()
        waitForServer(attempts: 0)
    }

    // 找一个空闲端口
    static func freePort() -> Int {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                _ = Darwin.bind(fd, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        var out = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        withUnsafeMutablePointer(to: &out) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                _ = Darwin.getsockname(fd, sa, &len)
            }
        }
        close(fd)
        let p = Int(UInt16(bigEndian: out.sin_port))
        return p > 1024 ? p : 8765
    }

    func buildWindow() {
        let size = NSSize(width: 1320, height: 860)
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "懒大王视频工作台"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.backgroundColor = NSColor(calibratedRed: 0.02, green: 0.04, blue: 0.03, alpha: 1)
        window.minSize = NSSize(width: 1080, height: 720)
        window.center()

        let cfg = WKWebViewConfiguration()
        webView = WKWebView(frame: NSRect(origin: .zero, size: size), configuration: cfg)
        webView.navigationDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.autoresizingMask = [.width, .height]
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func startServer() {
        let res = Bundle.main.resourcePath ?? ""
        let script = res + "/studio/server.py"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = ["-u", script]
        var env = ProcessInfo.processInfo.environment
        env["STUDIO_PORT"] = String(port)
        env["PYTHONUNBUFFERED"] = "1"
        env["STUDIO_PARENT_WATCH"] = "1"      // 让后端在父进程退出时自杀
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run(); server = p } catch { NSLog("server start failed: \(error)") }
    }

    func waitForServer(attempts: Int) {
        if attempts > 120 { showError("服务启动超时"); return }
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/stats") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                DispatchQueue.main.async { self.load() }
            } else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                    self.waitForServer(attempts: attempts + 1)
                }
            }
        }.resume()
    }

    func load() {
        guard let url = URL(string: "http://127.0.0.1:\(port)/?app=1") else { return }
        webView.load(URLRequest(url: url))
    }

    func showError(_ msg: String) {
        let a = NSAlert()
        a.messageText = "懒大王视频工作台 启动失败"
        a.informativeText = msg
        a.addButton(withTitle: "退出")
        a.runModal()
        NSApp.terminate(nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ note: Notification) {
        guard let p = server, p.isRunning else { return }
        kill(p.processIdentifier, SIGKILL)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
