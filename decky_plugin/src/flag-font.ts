// "Ludo Flags" for Steam: the same font desktop/src/host/host.css declares.
// Steam has no emoji font of its own on some devices (the RG556 has none), and
// there flags drew as nothing. The font is added to every Steam window's
// document, since a FontFace belongs to the document that draws with it; the
// font is fetched at once, so the first flag drawn already has it.
const URL_ = "http://127.0.0.1:1337/plugins/Ludo/assets/ludo-flags.woff2";

export function loadFlagFont() {
  const docs = new Set<Document>([document]);
  try {
    for (const w of (window as any).SteamUIStore?.WindowStore?.SteamUIWindows ?? []) {
      const d = w?.m_BrowserWindow?.document;
      if (d) docs.add(d);
    }
  } catch { /* no window store: the shared context alone */ }
  for (const d of docs) {
    try {
      const fonts: any = d.fonts;
      if ([...fonts].some((f: FontFace) => f.family.replace(/"/g, "") === "Ludo Flags")) continue;
      const FF = (d.defaultView as any)?.FontFace ?? FontFace;
      const face = new FF("Ludo Flags", `url(${URL_})`, { unicodeRange: "U+1F1E6-1F1FF, U+1F30D-1F310" });
      fonts.add(face);
      // Fetched now, from Decky on this machine: waiting for the first flag
      // to ask for it shows that flag as two boxes until it arrives.
      face.load().catch(() => { });
    } catch { /* leave flags to the system font */ }
  }
}
