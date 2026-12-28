import SwiftUI

/// `@State` is a macro in recent SDKs, and its compiler plugin ships only with Xcode.
/// The property wrapper behind it still exists, so this builds with the
/// Command Line Tools alone. Use `@ViewState` wherever you would write `@State`.
typealias ViewState = SwiftUI.State
