// File Path: frontend/tests/router.spec.ts
// Timestamp: 2026-12-11T00:00:00+08:00
// Version: v0.1

import { beforeEach, describe, expect, it } from "vitest";

import router from "../src/router";

describe("router guard", () => {
  beforeEach(async () => {
    localStorage.clear();
    await router.replace("/login");
  });

  it("sends a visitor without a token to the login page", async () => {
    await router.push("/dashboard");
    expect(router.currentRoute.value.path).toBe("/login");
  });

  it("lets a visitor without a token open the register page", async () => {
    await router.push("/register");
    expect(router.currentRoute.value.path).toBe("/register");
  });

  it("sends a signed-in user away from the login page", async () => {
    localStorage.setItem("access_token", "token-value");
    await router.push("/register");
    expect(router.currentRoute.value.path).toBe("/dashboard");
  });
});
