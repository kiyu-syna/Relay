import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { ProfileConfig } from "../../../shared/types";
import { useBrowserProfileSettings } from "./useBrowserProfileSettings";

const profile = {
  id: "1",
  name: "Profile 1",
  browser: {},
} as ProfileConfig;

describe("useBrowserProfileSettings", () => {
  it("updates the run mode without changing unrelated profile data", () => {
    const { result } = renderHook(() => {
      const [profiles, setProfiles] = useState<Record<string, ProfileConfig>>({ "1": profile });
      const settings = useBrowserProfileSettings({ profiles, setProfiles });
      return { profiles, ...settings };
    });

    act(() => result.current.setBrowserRunMode("1", "headless"));
    expect(result.current.profiles["1"].browser).toMatchObject({ headless: true, background: false });

    act(() => result.current.setBrowserRunMode("1", "offscreen"));
    expect(result.current.profiles["1"].browser).toMatchObject({ headless: false, background: false });
    expect(result.current.profiles["1"].name).toBe("Profile 1");
  });
});
