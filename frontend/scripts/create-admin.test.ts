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
  it("rejects unknown flags", () => {
    expect(() => parseArgs(["--username", "eli", "--nope"])).toThrow(
      "Unknown argument",
    );
  });
});
