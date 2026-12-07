// Saved descriptions and hashtag sets, the same idea as the browser extension's "Mẫu mô tả".

export type CaptionTemplate = { id: string; name: string; text: string };

/** Written in a caption or a template, it stands for the video's own description. */
export const ORIGINAL = "{goc}";
export const TEMPLATE_LIMIT = 30;

const LIST_KEY = "relay:caption-templates";
const CHOSEN_KEY = "relay:caption-template";

export function loadTemplates(): CaptionTemplate[] {
  try {
    const list = JSON.parse(localStorage.getItem(LIST_KEY) || "[]");
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

export const saveTemplates = (list: CaptionTemplate[]) => localStorage.setItem(LIST_KEY, JSON.stringify(list));

export const loadChosen = () => localStorage.getItem(CHOSEN_KEY) || "";

export const saveChosen = (id: string) => localStorage.setItem(CHOSEN_KEY, id);

/** What a new video's description starts as: the template used last. */
export const startingCaption = () => loadTemplates().find((item) => item.id === loadChosen())?.text || "";

/**
 * The description after a template is pressed. In it already: taken out. A box that is empty or
 * holds only another template: replaced. Words typed by hand are never lost, the template goes below.
 */
export function pressTemplate(caption: string, template: CaptionTemplate, all: CaptionTemplate[]) {
  if (caption.includes(template.text)) return caption.replace(template.text, "").replace(/\n{3,}/g, "\n\n").trim();
  if (!caption.trim() || all.some((item) => item.text === caption)) return template.text;
  return `${caption.trimEnd()}\n${template.text}`;
}
