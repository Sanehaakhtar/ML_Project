/**
 * One-time move of browser storage written under the old product name (aabflow-*) to the
 * FairFlow keys. Imported first in main.tsx so it runs before any store reads storage.
 */
const OLD_PREFIX = "aabflow-";
const NEW_PREFIX = "fairflow-";

function migrate(storage: Storage) {
  const oldKeys: string[] = [];
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (key?.startsWith(OLD_PREFIX)) oldKeys.push(key);
  }
  for (const key of oldKeys) {
    const next = NEW_PREFIX + key.slice(OLD_PREFIX.length);
    const value = storage.getItem(key);
    if (value !== null && storage.getItem(next) === null) storage.setItem(next, value);
    storage.removeItem(key);
  }
}

try {
  migrate(localStorage);
  migrate(sessionStorage);
} catch {
  // Storage can be blocked (private mode); the app then simply starts with defaults.
}
