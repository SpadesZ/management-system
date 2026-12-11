// File Path: frontend/tests/http.spec.ts
// Timestamp: 2026-12-11T00:00:00+08:00
// Version: v0.1

import type { AxiosAdapter, InternalAxiosRequestConfig } from "axios";
import { AxiosError } from "axios";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import http from "../src/api/http";

const originalAdapter = http.defaults.adapter;

describe("http client", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    http.defaults.adapter = originalAdapter;
  });

  it("sends the stored token as a Bearer header", async () => {
    let seen: InternalAxiosRequestConfig | undefined;
    const adapter: AxiosAdapter = async (config) => {
      seen = config;
      return { data: {}, status: 200, statusText: "OK", headers: {}, config };
    };
    http.defaults.adapter = adapter;
    localStorage.setItem("access_token", "abc");

    await http.get("/healthz");

    expect(seen?.headers.Authorization).toBe("Bearer abc");
  });

  it("drops the token when the API answers 401", async () => {
    const adapter: AxiosAdapter = async (config) => {
      const response = { data: {}, status: 401, statusText: "Unauthorized", headers: {}, config };
      throw new AxiosError("unauthorized", "ERR_BAD_REQUEST", config, null, response);
    };
    http.defaults.adapter = adapter;
    localStorage.setItem("access_token", "expired");
    window.history.replaceState({}, "", "/login");

    await expect(http.get("/me")).rejects.toBeInstanceOf(AxiosError);
    expect(localStorage.getItem("access_token")).toBeNull();
  });
});
