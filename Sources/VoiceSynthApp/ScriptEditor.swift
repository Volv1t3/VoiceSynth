import AppKit
import SwiftUI
import VoiceSynthCore

/// Lets the toolbar act on the text view's selection.
@MainActor
final class EditorProxy {
    weak var textView: NSTextView?

    /// Inserts at the cursor, adding spaces so tags don't touch words.
    func insert(_ tag: String) {
        guard let view = textView else { return }
        let text = view.string as NSString
        let range = view.selectedRange()
        let end = range.location + range.length
        let before = range.location > 0 ? text.substring(with: NSRange(location: range.location - 1, length: 1)) : " "
        let after = end < text.length ? text.substring(with: NSRange(location: end, length: 1)) : ""
        let isSpace = { (s: String) in s.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        replace(range, with: (isSpace(before) ? "" : " ") + tag + (!after.isEmpty && isSpace(after) ? "" : " "))
    }

    func wrap(_ open: String, _ close: String) {
        guard let view = textView else { return }
        let range = view.selectedRange()
        replace(range, with: open + (view.string as NSString).substring(with: range) + close)
        if range.length == 0 {
            view.setSelectedRange(NSRange(location: range.location + (open as NSString).length, length: 0))
        }
    }

    /// Repeats the word at the cursor: "I" becomes "I... I".
    func stammer() {
        guard let view = textView else { return }
        let text = view.string as NSString
        guard text.length > 0 else { return }
        let word = view.selectionRange(forProposedRange: view.selectedRange(), granularity: .selectByWord)
        let content = text.substring(with: word).trimmingCharacters(in: .whitespacesAndNewlines)
        guard content.contains(where: \.isLetter) else { return }
        replace(NSRange(location: word.location, length: 0), with: content + "... ")
    }

    /// Goes through the text view so undo works.
    private func replace(_ range: NSRange, with string: String) {
        guard let view = textView, view.shouldChangeText(in: range, replacementString: string) else { return }
        view.textStorage?.replaceCharacters(in: range, with: string)
        view.didChangeText()
        view.setSelectedRange(NSRange(location: range.location + (string as NSString).length, length: 0))
        view.window?.makeFirstResponder(view)
    }
}

/// Plain-text editor that colors the markup tags.
struct ScriptEditor: NSViewRepresentable {
    @Binding var text: String
    let proxy: EditorProxy

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        guard let view = scroll.documentView as? NSTextView else { return scroll }
        view.delegate = context.coordinator
        view.isRichText = false
        view.allowsUndo = true
        view.font = Self.font
        view.textContainerInset = NSSize(width: 10, height: 12)
        // Automatic substitutions would corrupt tags and quotes.
        view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false
        view.isAutomaticTextReplacementEnabled = false
        view.isContinuousSpellCheckingEnabled = true
        view.string = text
        proxy.textView = view
        Self.highlight(view)
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.parent = self
        guard let view = scroll.documentView as? NSTextView, view.string != text else { return }
        view.string = text
        Self.highlight(view)
    }

    static let font = NSFont.systemFont(ofSize: 15)

    static func highlight(_ view: NSTextView) {
        guard let storage = view.textStorage else { return }
        storage.beginEditing()
        storage.setAttributes([.font: font, .foregroundColor: NSColor.textColor],
                              range: NSRange(location: 0, length: storage.length))
        for tag in ScriptMarkup.highlights(in: view.string) {
            let color: NSColor
            switch tag.kind {
            case .hint: color = .systemBlue
            case .exactPause, .split: color = .systemPurple
            case .tone: color = .systemOrange
            case .unknown: color = .systemRed
            }
            storage.addAttributes([
                .foregroundColor: color,
                .backgroundColor: color.withAlphaComponent(0.13),
                .font: NSFont.monospacedSystemFont(ofSize: 12, weight: .medium),
            ], range: tag.range)
        }
        storage.endEditing()
        view.typingAttributes = [.font: font, .foregroundColor: NSColor.textColor]
    }

    @MainActor
    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: ScriptEditor
        init(_ parent: ScriptEditor) { self.parent = parent }

        func textDidChange(_ notification: Notification) {
            guard let view = notification.object as? NSTextView else { return }
            // Don't restyle while an accent or input method is mid-composition.
            if !view.hasMarkedText() { ScriptEditor.highlight(view) }
            parent.text = view.string
        }
    }
}
