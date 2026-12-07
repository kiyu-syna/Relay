import { useI18n } from "../../shared/i18n";
import type { DiscoverySettings } from "./discoveryModel";

type FilterKey = "tab" | "sort_type" | "publish_time" | "duration";

interface Props {
  settings: DiscoverySettings;
  disabled: boolean;
  onChange(changes: Partial<DiscoverySettings>): void;
}

/** The tabs and filters of Douyin's search page, with its Chinese names. Its scope and content filters stay unlimited. */
export default function DouyinFilters({ settings, disabled, onChange }: Props) {
  const { l } = useI18n();
  const groups: { key: FilterKey; title: string; zh: string; choices: [string | number, string, string][] }[] = [
    { key: "tab", title: "Tab", zh: "分类", choices: [["general", l("Tổng hợp", "All", "综合"), "综合"], ["video", "Video", "视频"]] },
    {
      key: "sort_type", title: l("Sắp xếp", "Sort", "排序"), zh: "排序依据",
      choices: [[0, l("Tổng hợp", "Relevance", "综合排序"), "综合排序"], [2, l("Mới nhất", "Newest", "最新发布"), "最新发布"], [1, l("Nhiều like nhất", "Most liked", "最多点赞"), "最多点赞"]],
    },
    {
      key: "publish_time", title: l("Đăng trong", "Posted within", "发布时间"), zh: "发布时间",
      choices: [[0, l("Không giới hạn", "Any", "不限"), "不限"], [1, l("1 ngày", "1 day", "一天内"), "一天内"], [7, l("1 tuần", "1 week", "一周内"), "一周内"], [180, l("6 tháng", "6 months", "半年内"), "半年内"]],
    },
    {
      key: "duration", title: l("Thời lượng", "Duration", "视频时长"), zh: "视频时长",
      choices: [[0, l("Không giới hạn", "Any", "不限"), "不限"], [1, l("Dưới 1 phút", "Under 1 min", "1分钟以下"), "1分钟以下"], [2, l("1-5 phút", "1-5 min", "1-5分钟"), "1-5分钟"], [3, l("Trên 5 phút", "Over 5 min", "5分钟以上"), "5分钟以上"]],
    },
  ];

  return (
    <>
      {groups.map((group) => (
        <label key={group.key} className="disc-inline" title={group.zh}>
          {group.title}
          <select
            // Lit while it narrows the search.
            className={settings[group.key] === group.choices[0][0] ? "" : "on"}
            value={String(settings[group.key])}
            disabled={disabled}
            onChange={(event) => {
              const choice = group.choices.find(([value]) => String(value) === event.target.value);
              if (choice) onChange({ [group.key]: choice[0] });
            }}
          >
            {group.choices.map(([value, label, zh]) => (
              <option key={value} value={value} title={zh}>
                {label}
              </option>
            ))}
          </select>
        </label>
      ))}
    </>
  );
}
