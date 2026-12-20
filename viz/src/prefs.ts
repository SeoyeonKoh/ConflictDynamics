// Per-viewer conveniences kept in this browser: the UI language and the colour theme.
export type Lang = 'ko' | 'en';
export type Theme = 'light' | 'dark' | 'system';

const read = (key: string): string | null => {
  try { return localStorage.getItem(key); } catch { return null; }
};
const write = (key: string, value: string) => {
  try { localStorage.setItem(key, value); } catch { /* private mode: this visit only */ }
};

export const getSideHidden = () => read('cd.side') === 'hidden';
export const setSideHidden = (hidden: boolean) => write('cd.side', hidden ? 'hidden' : 'shown');

export const getSideWidth = () => Number(read('cd.sideWidth')) || null;
export const setSideWidth = (px: number) => write('cd.sideWidth', String(Math.round(px)));

export const getLang = (): Lang => (read('cd.lang') === 'en' ? 'en' : 'ko');
export const setLang = (lang: Lang) => write('cd.lang', lang);
export const getTheme = (): Theme => {
  const theme = read('cd.theme');
  return theme === 'light' || theme === 'dark' ? theme : 'system';
};
export function setTheme(theme: Theme) {
  write('cd.theme', theme);
  applyTheme();
}

/** Runs the viewer marked with a heart in the replay list, by run path. */
export const getLiked = (): Set<string> => {
  try { return new Set(JSON.parse(read('cd.liked') ?? '[]') as string[]); } catch { return new Set(); }
};
export const setLiked = (runs: Set<string>) => write('cd.liked', JSON.stringify([...runs]));

/** What a million tokens cost, in USD, as the viewer typed it: turns estimates into money. */
export const getPrice = () => Number(read('cd.price')) || null;
export const setPrice = (usd: number | null) => write('cd.price', usd ? String(usd) : '');

const dark = matchMedia('(prefers-color-scheme: dark)');
export function applyTheme() {
  const theme = getTheme();
  document.documentElement.dataset.theme = theme === 'system' ? (dark.matches ? 'dark' : 'light') : theme;
}
dark.addEventListener('change', applyTheme);
