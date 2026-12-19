import { afterEach, describe, expect, it, vi } from "vitest";
import { evaluatePassword } from "./passwordStrength.js";
import { fetchSession } from "../api/client.js";

describe("evaluatePassword", () => {
  it("rejects weak passwords missing length or character classes", () => {
    expect(evaluatePassword("short1!A").isValid).toBe(false);
    expect(evaluatePassword("alllowercase123!").isValid).toBe(false);
    expect(evaluatePassword("ALLUPPERCASE123!").isValid).toBe(false);
    expect(evaluatePassword("NoDigitsHereAtAll!").isValid).toBe(false);
    expect(evaluatePassword("NoSpecialChars1234").isValid).toBe(false);
    expect(evaluatePassword("A1!a".repeat(35)).isValid).toBe(false);
  });

  it("accepts strong passwords meeting all requirements", () => {
    const res = evaluatePassword("StrongCoffeePass99!");
    expect(res.isValid).toBe(true);
    expect(res.rules.every((r) => r.met)).toBe(true);
  });
});

describe("api client non-JSON handling", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("throws a clear backend configuration error instead of JSON.parse on HTML fallback", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      statusText: "OK",
      headers: new Headers({ "content-type": "text/html; charset=utf-8" }),
      json: () => Promise.reject(new SyntaxError("unexpected character at line 1 column 1")),
    });

    await expect(fetchSession()).rejects.toThrow(/No BrewTIPO backend server is connected/i);
  });
});
