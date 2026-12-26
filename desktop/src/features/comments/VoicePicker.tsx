import { useI18n } from "../../shared/i18n";
import { groupVoices, SAMPLE_POST, voiceHint, voiceName, voiceSample } from "./voices";

type Props = {
  styles: { id: string; name: string }[];
  value: string[];
  onChange(value: string[]): void;
};

/** The voices a rule writes in, each with the sentence it would write under the same post. */
export function VoicePicker({ styles, value, onChange }: Props) {
  const { l } = useI18n();
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((item) => item !== id) : [...value, id]);

  return (
    <div className="cm-voices" role="group" aria-label={l("Kiểu bình luận", "Comment voice", "评论风格")}>
      <div className="cm-choice cm-choice-top">
        <span>{l("Kiểu bình luận", "Voice", "评论风格")}</span>
        <p className="cm-voices-intro">
          {l("Tick kiểu bạn muốn. Tick nhiều kiểu thì mỗi bình luận dùng một kiểu, Relay đổi qua lại.", "Tick the one you want. With several, each comment uses one and Relay switches between them.", "勾选想要的风格；勾选多种时，每条评论用一种，轮流使用。")}
          <br />
          {l(`Câu ghi kèm là ví dụ cho bài “${SAMPLE_POST[0]}”.`, `The sentence next to each is an example for the post “${SAMPLE_POST[1]}”.`, `旁边的句子是针对作品“${SAMPLE_POST[2]}”的示例。`)}
        </p>
      </div>
      {groupVoices(styles).map((group) => (
        <div key={group.id} className="cm-choice cm-choice-top cm-voice-group">
          <small>{l(group.label[0], group.label[1], group.label[2])}</small>
          <div>
            <div className="cm-voice-list">
              {group.styles.map((style) => {
                const on = value.includes(style.id);
                const name = voiceName(style.id, l, style.name);
                return (
                  <label key={style.id} className={`cm-voice ${on ? "on" : ""}`} title={voiceHint(style.id, l)}>
                    <input type="checkbox" checked={on} onChange={() => toggle(style.id)} aria-label={name} />
                    <b>{name}</b>
                    <span>{voiceSample(style.id, l)}</span>
                  </label>
                );
              })}
            </div>
            {group.id === "bold" && <p className="cm-voice-note">{l("Dễ gây cãi nhau và bị báo cáo, nên duyệt từng câu trước khi gửi.", "These start arguments and may get reported: review each one before it is sent.", "容易引发争吵或被举报，发送前建议逐条审核。")}</p>}
          </div>
        </div>
      ))}
      {value.length === 0 && <p className="cm-error strong">{l("Hãy chọn ít nhất một kiểu.", "Pick at least one voice.", "请至少选择一种风格。")}</p>}
    </div>
  );
}
