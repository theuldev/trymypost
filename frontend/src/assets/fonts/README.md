# Interface font

The application uses locally installed **San Francisco / SF Pro** typography. `styles/index.css` resolves the installed normal and italic variable faces by their local names under the CSS alias `SF Pro Local`, then falls back to Apple's native system font or installed SF Pro families. Tailwind and every interface control reuse the same `--font-sans` variable. The reference's compact, light typography is expressed with shared body/medium/semibold/bold weights of 400/450/500/600, 13px navigation (400, active 450), 12px chrome and 14px composer text.

On macOS, `-apple-system` / `BlinkMacSystemFont` resolves through the operating system. On Windows, the actual SF Pro face must be installed for the current user. The user requested a local installation from Apple's official package on 2026-11-14. `SF-Pro.ttf` and `SF-Pro-Italic.ttf` are installed at `%LOCALAPPDATA%\Microsoft\Windows\Fonts`, with per-user registrations. The font license is preserved at `%LOCALAPPDATA%\TryMyPost\FontLicenses\SF-Pro-License.rtf`. The application does not bundle or download these files. Without a local installation, the OS supplies its fallback.

Apple's [font documentation](https://developer.apple.com/documentation/technologyoverviews/fonts) instructs developers not to bundle SF Pro and related system fonts. Obtain a separate authorization before adding any Apple font binary for Windows distribution. Do not use Apple's download for mockups as evidence of redistribution rights.

Nunito has been removed at the user's request. No bundled Inter or Nunito replacement is used. Code previews and diagnostic identifiers retain their monospace typography.
