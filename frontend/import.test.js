import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseSource } from "./import.js";

test("paste and TXT preserve paise, rupees and message order", () => {
    const a = "₹42.05 paid at UBER on 01/02/2026";
    const b = "INR 100 credited to SALARY on 2026-02-02";
    assert.deepEqual(parseSource(" \r\n" + a + "\r\n\n" + b + " "), [{text:a}, {text:b}]);
});

test("accept the bundled export and bare JSON arrays", () => {
    const data = readFileSync(new URL("../data/mock_sms.json", import.meta.url), "utf8");
    const rows = parseSource(data, true);
    assert.equal(rows.length, 48);
    assert.deepEqual(rows, parseSource(JSON.stringify(rows)));
});

test("allow only expected fields", () => {
    const row = { text: "Rs 1 paid at CAFE", date: "2026-03-04", category: "other", id: "x" };
    assert.deepEqual(parseSource(JSON.stringify([{ ...row, sender: "private" }])), [row]);
});

test("reject malformed and oversized files and rows", () => {
    for (const text of ["", "{", "[]", "[null]", '[{"text":4}]', '{"messages":true}',
        '[{"text":"x","id":""}]', "a".repeat(4097), "a\n".repeat(1001), "₹".repeat(800000)]) {
        assert.throws(() => parseSource(text));
    }
    assert.throws(() => parseSource("not JSON", true));
    assert.equal(parseSource("a\n".repeat(1000)).length, 1000);
});
