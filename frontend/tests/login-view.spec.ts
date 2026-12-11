// File Path: frontend/tests/login-view.spec.ts
// Timestamp: 2026-12-11T00:00:00+08:00
// Version: v0.1

import ElementPlus from "element-plus";
import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";

import LoginView from "../src/views/LoginView.vue";

describe("LoginView", () => {
  it("renders the login form and the register button", async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: "/login", component: LoginView },
        { path: "/register", component: { template: "<div />" } },
      ],
    });
    await router.push("/login");
    await router.isReady();

    const wrapper = mount(LoginView, { global: { plugins: [ElementPlus, router] } });

    expect(wrapper.text()).toContain("LLM FinOps 登入");
    expect(wrapper.findAll("input").length).toBeGreaterThanOrEqual(2);
    expect(wrapper.text()).toContain("註冊新帳號");
  });
});
