import { describe, expect, it } from "vitest";

import { parseArgs } from "./create-admin-args.ts";

describe("parseArgs", () => {
  it("defaults the email from the username", () => {
    expect(parseArgs(["--username", "eli"])).toEqual({
      username: "eli",
      email: "eli@staff.commercelab.invalid",
    });
  });
  it("accepts an explicit email and the = form", () => {
    expect(parseArgs(["--username=eli", "--email", "a@b.co"])).toEqual({
      username: "eli",
      email: "a@b.co",
    });
  });
  it("rejects a missing username", () => {
    expect(() => parseArgs([])).toThrow("Missing --username");
    expect(() => parseArgs(["--username", " "])).toThrow("Missing --username");
  });
  it("rejects --password in either form", () => {
    const msg =
      "Pass the password through the prompt or ADMIN_PASSWORD, never as an argument.";
    expect(() => parseArgs(["--username", "eli", "--password", "x"])).toThrow(
      msg,
    );
    expect(() => parseArgs(["--username", "eli", "--password=x"])).toThrow(msg);
  });
  it("falls back to ADMIN_USERNAME and ADMIN_EMAIL from env, with CLI overriding env", () => {
    expect(parseArgs([], { ADMIN_USERNAME: "staff", ADMIN_EMAIL: "staff@shop.test" })).toEqual({
      username: "staff",
      email: "staff@shop.test",
    });
    expect(
      parseArgs(["--username", "eli"], { ADMIN_USERNAME: "staff", ADMIN_EMAIL: "staff@shop.test" }),
    ).toEqual({
      username: "eli",
      email: "staff@shop.test",
    });
  });
  it("rejects unknown flags", () => {
    expect(() => parseArgs(["--username", "eli", "--nope"])).toThrow(
      "Unknown argument",
    );
  });
});
