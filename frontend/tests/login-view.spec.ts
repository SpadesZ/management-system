// File Path: frontend/tests/login-view.spec.ts
// Timestamp: 2026-12-20T12:00:00+08:00
// Version: v0.2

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

  it("starts with empty email and password fields (MS-D25)", async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: "/login", component: LoginView }],
    });
    await router.push("/login");
    await router.isReady();

    const wrapper = mount(LoginView, { global: { plugins: [ElementPlus, router] } });
    await wrapper.vm.$nextTick();

    const inputs = wrapper.findAll("input");
    expect(inputs.length).toBeGreaterThanOrEqual(2);
    for (const input of inputs) {
      expect((input.element as HTMLInputElement).value).toBe("");
    }
  });
});
