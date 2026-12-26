import { expect, it } from "vitest";
import { captureCode, getCode, getGroupId, setGroupId, shareLink } from "./group.js";

function memory() {
  const map = new Map();
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, v),
    removeItem: (k) => map.delete(k),
  };
}

it("keeps the code from a shared link and clears the address bar", () => {
  const storage = memory();
  const replaced = [];
  const history = { replaceState: (_state, _title, url) => replaced.push(url) };
  const link = new URL(shareLink("http://app.test", "Ab_9-z"));

  expect(captureCode(link, history, storage)).toBe(true);
  expect(getCode(storage)).toBe("Ab_9-z");
  expect(replaced).toEqual(["/"]);
});

it("ignores other addresses", () => {
  const storage = memory();
  for (const hash of ["", "#group=", "#group=a b", "#other=1"]) {
    expect(captureCode({ hash }, null, storage)).toBe(false);
  }
  expect(getCode(storage)).toBeNull();
});

it("remembers the open group", () => {
  const storage = memory();
  setGroupId(storage, 7);
  expect(getGroupId(storage)).toBe(7);
  setGroupId(storage, null);
  expect(getGroupId(storage)).toBeNull();
});
