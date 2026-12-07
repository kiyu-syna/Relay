import { Check, Plus, Quote, Trash2 } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { useI18n } from "../../shared/i18n";
import { type CaptionTemplate, loadChosen, loadTemplates, ORIGINAL, pressTemplate, saveChosen, saveTemplates, TEMPLATE_LIMIT } from "./captionTemplates";

/** The description box with its saved templates. */
export default function CaptionBox({ value, original, onChange }: {
  value: string;
  /** The video's description, translated when it was: what {goc} stands for. */
  original: string;
  onChange(next: string): void;
}) {
  const { l } = useI18n();
  const box = useRef<HTMLTextAreaElement>(null);
  const [templates, setTemplates] = useState(loadTemplates);
  const [chosenId, setChosenId] = useState(loadChosen);
  /** The name being typed for a new template, null while none is being saved. */
  const [name, setName] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const chosen = templates.find((item) => item.id === chosenId);

  function choose(id: string) {
    setChosenId(id);
    saveChosen(id);
  }

  function keep(list: CaptionTemplate[]) {
    setTemplates(list);
    saveTemplates(list);
  }

  function press(template: CaptionTemplate) {
    choose(value.includes(template.text) ? "" : template.id);
    setNote("");
    onChange(pressTemplate(value, template, templates));
  }

  function create(event: FormEvent) {
    event.preventDefault();
    const label = (name || "").trim();
    if (!label || !value.trim()) return;
    if (templates.some((item) => item.name.toLowerCase() === label.toLowerCase())) {
      setNote(l(`Đã có mẫu “${label}”, đặt tên khác.`, `“${label}” exists, use another name.`, `“${label}”已存在，请换个名称。`));
      return;
    }
    const template = { id: `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, name: label, text: value.trim() };
    keep([...templates, template]);
    choose(template.id);
    setName(null);
    setNote("");
  }

  function insertOriginal() {
    const start = box.current?.selectionStart ?? value.length;
    const end = box.current?.selectionEnd ?? value.length;
    onChange(value.slice(0, start) + ORIGINAL + value.slice(end));
    box.current?.focus();
  }

  return (
    <>
      <div className="disc-tpls" role="group" aria-label={l("Mẫu đã lưu", "Saved templates", "已存模板")}>
        {templates.map((template) => (
          <button type="button" key={template.id} className="disc-tpl" title={template.text} aria-pressed={value.includes(template.text)} onClick={() => press(template)}>
            {template.name}
          </button>
        ))}
        <button
          type="button"
          className="disc-tpl add"
          disabled={!value.trim() || templates.length >= TEMPLATE_LIMIT}
          title={l("Lưu nội dung đang gõ (mô tả, hashtag) thành mẫu", "Save what is typed (words, hashtags) as a template", "将当前内容存为模板")}
          onClick={() => setName("")}
        >
          <Plus size={12} /> {l("Lưu thành mẫu", "Save as template", "存为模板")}
        </button>
      </div>
      {name !== null && (
        <form className="disc-publish-row" onSubmit={create}>
          <input
            autoFocus
            value={name}
            maxLength={40}
            aria-label={l("Tên mẫu", "Template name", "模板名称")}
            placeholder={l("Tên mẫu, ví dụ: Valorant", "Name, e.g. Valorant", "名称，例如：Valorant")}
            onChange={(event) => setName(event.target.value)}
          />
          <button type="submit" className="small-button primary" disabled={!name.trim()}>
            {l("Lưu", "Save", "保存")}
          </button>
          <button type="button" className="small-button" onClick={() => setName(null)}>
            {l("Hủy", "Cancel", "取消")}
          </button>
        </form>
      )}
      {note && <small className="disc-publish-note">{note}</small>}
      <textarea
        ref={box}
        value={value}
        maxLength={10000}
        rows={6}
        aria-label={l("Mô tả", "Caption", "文案")}
        placeholder={l("Gõ mô tả hoặc chọn một mẫu...", "Write, or pick a template...", "输入文案或选择模板...")}
        onChange={(event) => onChange(event.target.value)}
      />
      <div className="disc-publish-row">
        <button
          type="button"
          className="small-button"
          title={l(`Chèn ${ORIGINAL}: chỗ này được thay bằng mô tả của video, bản tiếng Việt đã dịch`, `Inserts ${ORIGINAL}, replaced by the video's description, translated when there is a translation`, `插入 ${ORIGINAL}，发布时替换为原视频文案`)}
          onClick={insertOriginal}
        >
          <Quote size={12} /> {l("Chèn mô tả gốc", "Insert original", "插入原文案")}
        </button>
        <span className="pc-spacer" />
        {chosen && value.trim() && !value.includes(chosen.text) && (
          <button type="button" className="small-button" title={chosen.name} onClick={() => keep(templates.map((item) => (item.id === chosen.id ? { ...item, text: value.trim() } : item)))}>
            <Check size={12} /> {l("Cập nhật mẫu", "Update template", "更新模板")}
          </button>
        )}
        {chosen && (
          <button
            type="button"
            className="small-button danger"
            title={l(`Xóa mẫu “${chosen.name}”`, `Delete “${chosen.name}”`, `删除“${chosen.name}”`)}
            aria-label={l("Xóa mẫu", "Delete template", "删除模板")}
            onClick={() => {
              // The description stays as typed; only the saved template goes.
              keep(templates.filter((item) => item.id !== chosen.id));
              choose("");
            }}
          >
            <Trash2 size={12} />
          </button>
        )}
      </div>
      {value.includes(ORIGINAL) && (
        <div className="disc-publish-preview">
          <b>{l("Sẽ đăng", "Will publish", "将发布")}</b>
          <p>{value.split(ORIGINAL).join(original).trim()}</p>
        </div>
      )}
    </>
  );
}
