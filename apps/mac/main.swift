// ReproOwl as a Mac app: one window on the local service. It starts the service when needed and leaves it running, so a test goes on after the window is closed.
import Cocoa
import WebKit

let home = URL(string: "http://127.0.0.1:47800/")!
let owl = (Bundle.main.object(forInfoDictionaryKey: "ReproOwlFolder") as? String ?? "") + "/owl"

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    let web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
    var window: NSWindow!

    func applicationDidFinishLaunching(_ n: Notification) {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1220, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "ReproOwl"
        window.minSize = NSSize(width: 380, height: 520)
        window.isReleasedWhenClosed = false
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("main")
        web.navigationDelegate = self
        web.uiDelegate = self
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        start()
    }

    func say(_ title: String, _ text: String) {
        let safe = text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        web.loadHTMLString(
            "<meta name=color-scheme content='light dark'><body style='font:15px/1.6 -apple-system;display:grid;place-content:center;height:90vh;text-align:center'><h2>\(title)</h2><p style='max-width:60ch;white-space:pre-wrap'>\(safe)</p>",
            baseURL: nil)
    }

    func run(_ word: String, then: @escaping (Bool, String) -> Void) {
        DispatchQueue.global().async {
            let p = Process()
            let pipe = Pipe()
            p.executableURL = URL(fileURLWithPath: owl)
            p.arguments = [word]
            p.standardOutput = pipe
            p.standardError = pipe
            var text = ""
            do {
                try p.run()
                p.waitUntilExit()  // before reading: the service it leaves behind keeps nothing of this pipe
                text = String(data: pipe.fileHandleForReading.availableData, encoding: .utf8) ?? ""
            } catch { text = error.localizedDescription }
            let ok = p.isRunning == false && text.isEmpty == false && p.terminationStatus == 0
            DispatchQueue.main.async { then(ok, text) }
        }
    }

    @objc func start() {
        say("Đang mở ReproOwl", "")
        run("up") { ok, text in
            if ok {
                self.web.load(URLRequest(url: home, cachePolicy: .reloadIgnoringLocalCacheData))
            } else {
                self.say("Không mở được ReproOwl", text + "\nỔ đĩa chứa ReproOwl đã cắm chưa? Bấm ⌘R để thử lại.")
            }
        }
    }

    @objc func stop() {
        run("down") { _, text in self.say("Dịch vụ đã tắt", text + "\nBấm ⌘R để mở lại.") }
    }

    // Everything that is not this service belongs to another program: VS Code, the browser.
    func webView(
        _ w: WKWebView, decidePolicyFor a: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = a.request.url, url.scheme != "about" else { return decisionHandler(.allow) }
        if url.host == home.host && url.port == home.port { return decisionHandler(.allow) }
        if ["http", "https", "vscode"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }

    func webView(
        _ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = a.request.url, ["http", "https", "vscode"].contains(url.scheme ?? "") {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    // `--picture <file>`: what the window shows, for checking a build without taking the screen.
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        guard let i = CommandLine.arguments.firstIndex(of: "--picture"), i + 1 < CommandLine.arguments.count,
            w.url?.host == home.host
        else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            w.takeSnapshot(with: nil) { image, _ in
                if let t = image?.tiffRepresentation,
                    let png = NSBitmapImageRep(data: t)?.representation(using: .png, properties: [:])
                {
                    try? png.write(to: URL(fileURLWithPath: CommandLine.arguments[i + 1]))
                }
                NSApp.terminate(nil)
            }
        }
    }

    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        if (e as NSError).code != NSURLErrorCancelled && (e as NSError).domain == NSURLErrorDomain {
            say("Mất kết nối với dịch vụ", "Bấm ⌘R để mở lại.")
        }
    }

    func applicationShouldHandleReopen(_ a: NSApplication, hasVisibleWindows: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }
}

let app = NSApplication.shared
let me = App()
let bar = NSMenu()
func menu(_ title: String, _ items: [(String, Selector?, String, AnyObject?)]) {
    let holder = NSMenuItem()
    let m = NSMenu(title: title)
    for (name, act, key, target) in items {
        if name == "-" {
            m.addItem(.separator())
            continue
        }
        let i = NSMenuItem(title: name, action: act, keyEquivalent: key)
        i.target = target
        m.addItem(i)
    }
    holder.submenu = m
    bar.addItem(holder)
}
menu(
    "ReproOwl",
    [
        ("Tải lại", #selector(App.start), "r", me), ("Tắt dịch vụ chạy nền", #selector(App.stop), "", me),
        ("-", nil, "", nil), ("Ẩn ReproOwl", #selector(NSApplication.hide(_:)), "h", nil),
        ("Thoát (dịch vụ vẫn chạy)", #selector(NSApplication.terminate(_:)), "q", nil),
    ])
menu(
    "Sửa",
    [
        ("Hoàn tác", Selector(("undo:")), "z", nil), ("Làm lại", Selector(("redo:")), "Z", nil), ("-", nil, "", nil),
        ("Cắt", #selector(NSText.cut(_:)), "x", nil), ("Chép", #selector(NSText.copy(_:)), "c", nil),
        ("Dán", #selector(NSText.paste(_:)), "v", nil), ("Chọn hết", #selector(NSText.selectAll(_:)), "a", nil),
    ])
menu(
    "Xem",
    [
        ("Quay lại", #selector(WKWebView.goBack(_:)), "[", me.web),
        ("Tiến tới", #selector(WKWebView.goForward(_:)), "]", me.web),
    ])
menu(
    "Cửa sổ",
    [
        ("Thu nhỏ", #selector(NSWindow.performMiniaturize(_:)), "m", nil),
        ("Đóng", #selector(NSWindow.performClose(_:)), "w", nil),
        ("Toàn màn hình", #selector(NSWindow.toggleFullScreen(_:)), "f", nil),
    ])
app.mainMenu = bar
app.delegate = me
app.setActivationPolicy(.regular)
app.run()
