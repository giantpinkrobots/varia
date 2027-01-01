import Cocoa
import Foundation

class Delegate: NSObject, NSApplicationDelegate {
    var urls: [String] = []

    func application(_ application: NSApplication, open incoming: [URL]) {
        urls += incoming.map { $0.absoluteString }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let resources = Bundle.main.bundleURL.appendingPathComponent("Contents/Resources")
        let path = resources.appendingPathComponent("Varia").path
        FileManager.default.changeCurrentDirectoryPath(resources.path)

        let argv = [path] + CommandLine.arguments.dropFirst() + urls

        var cArgs: [UnsafeMutablePointer<CChar>?] = argv.map { strdup($0) }
        cArgs.append(nil)

        execv(path, &cArgs)
        exit(1)
    }
}

let app = NSApplication.shared
let delegate = Delegate()
app.delegate = delegate
app.run()
