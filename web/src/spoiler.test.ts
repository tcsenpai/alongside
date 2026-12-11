import { expect, test } from "bun:test";
import { parseSpoilers } from "./spoiler";

test("plain text is one segment", () => expect(parseSpoilers("hello")).toEqual([{ text: "hello", spoiler: false }]));
test("splits around a spoiler", () =>
  expect(parseSpoilers("he dies ||in ep 3|| sadly")).toEqual([
    { text: "he dies ", spoiler: false }, { text: "in ep 3", spoiler: true }, { text: " sadly", spoiler: false }]));
test("two spoilers", () => expect(parseSpoilers("||a|| ||b||").filter((s) => s.spoiler).map((s) => s.text)).toEqual(["a", "b"]));
test("unclosed marker stays literal", () => expect(parseSpoilers("a || b")).toEqual([{ text: "a || b", spoiler: false }]));
test("empty spoiler is dropped, empty input is empty", () => {
  expect(parseSpoilers("||||")).toEqual([]);
  expect(parseSpoilers("")).toEqual([]);
});
