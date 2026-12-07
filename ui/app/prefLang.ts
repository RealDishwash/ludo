import { _broadcastLibRefresh } from "./events";
import { getLocale, t } from "./i18n";
import { getPrefLangFollowsUi, setPrefLang } from "./libcache";
import { rebuildLibrary, regroupLibrary, setPreferredLanguage } from "./rpc";
import { rememberRegionOrderChange } from "./regionOrder";
import { toaster } from "./toast";

// The preferred language (Settings ▸ Region order ▸ Preferred language) is a
// language code in the backend, which groups the library by it. "Same as
// Ludo" is this device's choice alone, so it is kept here and turned into a
// code on the way there.

/** Choose every game's tile again after a region order or language change.
 *  On the device when the library allows it; a library saved before versions
 *  were kept in full is fetched again instead, once. Returns the toast body. */
export async function regroupAfterOrderChange(): Promise<string> {
  const r = await regroupLibrary();
  if (r?.success || r?.busy) return t('regions.savedLocalBody');
  await rebuildLibrary();
  return t('regions.savedBody');
}

/** Save a preferred language and rebuild the library around it. */
export async function applyPreferredLanguage(code: string, { quiet = false } = {}) {
  try {
    // First, so a page that reads it while the save is in flight sees the new one.
    setPrefLang(code);
    rememberRegionOrderChange({ language: code });
    await setPreferredLanguage(code);
    const body = await regroupAfterOrderChange();
    if (!quiet) toaster.toast({ title: t('regions.saved'), body });
    _broadcastLibRefresh();
  } catch (e: any) {
    toaster.toast({ title: t('regions.notSaved'), body: String(e?.message ?? e) });
  }
}

/** With "Same as Ludo" on, bring the backend's language in line with the
 *  interface's, given what the backend holds now. */
export function syncPrefLangToUi(saved: string) {
  if (!getPrefLangFollowsUi()) return;
  const ui = getLocale();
  if (saved !== ui) applyPreferredLanguage(ui, { quiet: true });
}
