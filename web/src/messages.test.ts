import { expect, test } from "bun:test";
import type { Message } from "./api";
import { mergeMessages } from "./messages";

const m = (id: number, text = "t"): Message => ({ id, userId: 1, user: "a", text, spoiler: false, positionSec: null, ts: id });

test("merge keeps everything, once, oldest first", () => {
  expect(mergeMessages([m(1), m(3)], [m(2), m(3)]).map((x) => x.id)).toEqual([1, 2, 3]);
});
test("merge boundaries: empty sides and a refetch that lost a message the socket delivered", () => {
  expect(mergeMessages([], [])).toEqual([]);
  expect(mergeMessages([m(5)], []).map((x) => x.id)).toEqual([5]);
  expect(mergeMessages([], [m(2), m(1)]).map((x) => x.id)).toEqual([1, 2]);
  expect(mergeMessages([m(1), m(2), m(51)], [m(1), m(2)]).map((x) => x.id)).toEqual([1, 2, 51]);
});
