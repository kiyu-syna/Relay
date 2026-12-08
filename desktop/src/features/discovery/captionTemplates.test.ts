import { describe, expect, it } from "vitest";
import { fillOriginal, keepOriginal, withoutHashtags } from "./captionTemplates";

describe("{goc}", () => {
  it("takes the words of the description and leaves its hashtags", () => {
    expect(withoutHashtags("Chọn con người bạn muốn #ASCE #PHÙ HỢP #Thay đổi chính mình")).toBe("Chọn con người bạn muốn");
    expect(withoutHashtags("停止抱怨#健身#瘦子")).toBe("停止抱怨");
    expect(withoutHashtags("#健身 #瘦子 停止抱怨")).toBe("停止抱怨");
    expect(withoutHashtags("#健身#瘦子")).toBe("");
  });

  it("saves a template without one video's words", () => {
    expect(keepOriginal("Cố lên\n#gym", "Cố lên #健身")).toBe("{goc}\n#gym");
    expect(keepOriginal("#gym", "#健身")).toBe("#gym");
  });

  it("starts the template's own hashtags on a new line", () => {
    expect(fillOriginal("{goc}#gym #xuhuong", "Cố lên #健身")).toBe("Cố lên\n#gym #xuhuong");
    expect(fillOriginal("{goc}#gym", "#健身")).toBe("#gym");
  });
});
