/** The shared group link, `<origin>/#group=<code>`, and which group is open. */
const CODE_KEY = "genie_group_code";
const ID_KEY = "genie_group_id";

/** Keep the code through login or signup, and take it out of the address bar. */
export function captureCode(location, history, storage) {
  const match = /^#group=([A-Za-z0-9_-]+)$/.exec(location.hash);
  if (!match) return false;
  storage.setItem(CODE_KEY, match[1]);
  history.replaceState(null, "", location.pathname + location.search);
  return true;
}

export const getCode = (storage) => storage.getItem(CODE_KEY);
export const clearCode = (storage) => storage.removeItem(CODE_KEY);

export const getGroupId = (storage) => Number(storage.getItem(ID_KEY)) || null;
export function setGroupId(storage, id) {
  if (id) storage.setItem(ID_KEY, String(id));
  else storage.removeItem(ID_KEY);
}

export const shareLink = (origin, code) => `${origin}/#group=${code}`;
