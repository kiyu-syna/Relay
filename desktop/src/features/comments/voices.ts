type L = (vi: string, en: string, zh: string) => string;
type Text = readonly [string, string, string];
export type VoiceGroup = "everyday" | "fun" | "bold";
type Voice = { group: VoiceGroup; label: Text; hint: Text; sample?: Text };

/** The post the samples below comment on: the same one for every voice, so they can be compared. */
export const SAMPLE_POST: Text = ["Phở bò nhà nấu, ninh xương 12 tiếng", "Homemade beef pho, bones simmered 12 hours", "自家牛肉粉，骨头熬12小时"];

/** How each AI voice (``comment_ai.STYLES`` in the backend, same ids) is shown and explained. The samples are what the
 * AI wrote for ``SAMPLE_POST``. */
const VOICES: Record<string, Voice> = {
  crowd: {
    group: "everyday",
    label: ["Hòa theo bình luận dưới bài", "Blend in with the comments", "融入评论区"],
    hint: ["bắt chước giọng, độ dài và emoji của những người đang bình luận", "copies the tone, length and emoji people already use there", "模仿评论区的语气、长短和表情"],
    sample: ["12 tiếng thơm lắm mà đứng canh chắc xỉu luôn 😅", "12 hours smells amazing but I'd pass out watching that pot 😅", "12小时肯定很香，但守着锅我得困晕 😅"],
  },
  natural: {
    group: "everyday",
    label: ["Tự nhiên, thân thiện", "Natural, friendly", "自然友好"],
    hint: ["như một người lướt mạng bình thường", "like anyone scrolling by", "像普通网友"],
    sample: ["12 tiếng mà nước trong veo vậy là đáng lắm, chắc thơm lừng cả nhà", "12 hours and a broth that clear? Worth it, the house must smell great", "熬12小时汤还这么清，值了，家里一定很香"],
  },
  creator: {
    group: "everyday",
    label: ["Chủ kênh trả lời fan", "Creator answering fans", "博主回复粉丝"],
    hint: ["cảm ơn, đáp đúng câu hỏi; hợp với bài của chính bạn", "thanks and answers; for your own posts", "感谢并回答，适合自己的作品"],
    sample: ["Cảm ơn cả nhà đã khen nồi phở! Công thức mình sẽ đăng sớm nhé 🍜", "Thanks for all the love! I'll post the recipe soon 🍜", "谢谢大家夸奖！配方很快就发 🍜"],
  },
  curious: {
    group: "everyday",
    label: ["Hay thắc mắc", "Curious", "好奇提问"],
    hint: ["hỏi một câu cụ thể để người khác muốn trả lời", "asks something specific people want to answer", "提出具体的问题引人回答"],
    sample: ["Ninh 12 tiếng có phải châm nước sôi liên tục không ạ?", "Do you have to keep topping up the water for 12 hours?", "熬12小时要一直加开水吗？"],
  },
  hype: {
    group: "everyday",
    label: ["Fan cứng", "Superfan", "铁粉"],
    hint: ["khen hết lời, đúng một chi tiết trong bài", "praises one detail to the skies", "热情夸赞某个细节"],
    sample: ["Ninh xương 12 tiếng là ĐỈNH luôn, nước dùng chắc ngọt đậm 🍜🔥", "12 hours of bones is INSANE, that broth must be so rich 🍜🔥", "骨头熬12小时太绝了，汤一定超浓 🍜🔥"],
  },
  // Older versions offered the language as a voice; only comments written back then still carry it.
  global: {
    group: "everyday",
    label: ["Theo ngôn ngữ của bài (quốc tế)", "In the post's language", "使用作品的语言"],
    hint: ["bài tiếng gì viết tiếng đó", "writes in whatever language the post uses", "作品用什么语言就用什么语言"],
  },
  playful: {
    group: "fun",
    label: ["Vui vẻ, bắt trend", "Playful", "活泼"],
    hint: ["hóm hỉnh nhẹ nhàng", "light and cheerful", "轻松俏皮"],
    sample: ["Ninh 12 tiếng chắc cả xóm ngửi mùi cũng no luôn 😄", "The whole street must be full just from the smell 😄", "整条街闻着味都饱了吧 😄"],
  },
  funny: {
    group: "fun",
    label: ["Hài hước", "Funny", "搞笑"],
    hint: ["đùa có ý, nói tỉnh bơ, quay xe ở cuối câu", "a deadpan joke with a twist", "一本正经地讲笑话"],
    sample: ["Ninh 12 tiếng chắc con bò kịp mọc lại lông rồi mới chịu nhả nước dùng", "After 12 hours the cow had time to grow its hair back", "熬了12小时，牛毛都快长回来了才肯出汤"],
  },
  npc: {
    group: "fun",
    label: ["NPC", "NPC", "NPC"],
    hint: ["thoại cụt lủn như nhân vật trong game: “Nội dung bổ ích quá ạ”", "flat stock lines, like a game character", "像游戏角色一样的平淡台词"],
    sample: ["Ninh xương 12 tiếng là hợp lý. Chúc bạn một ngày tốt lành", "Simmering bones for 12 hours is reasonable. Have a nice day", "熬骨12小时很合理。祝您有美好的一天"],
  },
  scientist: {
    group: "fun",
    label: ["Nhà khoa học", "Scientist", "科学家"],
    hint: ["phân tích chuyện đời thường nghiêm túc quá mức, không bịa số liệu", "over-serious analysis, no made-up figures", "过度严肃地分析日常，不编造数据"],
    sample: ["Giả thuyết: ninh lâu thì collagen thành gelatin. Kết luận: nước dùng sánh hơn", "Hypothesis: collagen turns to gelatin. Conclusion: a thicker broth", "假设：久熬使胶原蛋白变成明胶。结论：汤更浓稠"],
  },
  genz: {
    group: "fun",
    label: ["Gen Z", "Gen Z", "Z 世代"],
    hint: ["viết thường, câu cụt, một chút tiếng lóng", "lower case, clipped, a little slang", "小写短句，带点流行语"],
    sample: ["ninh 12 tiếng tiền gas chắc hơn tô phở luôn á", "12 hours?? the gas bill is the main dish fr", "熬12小时 燃气费比粉还贵吧"],
  },
  gossip: {
    group: "fun",
    label: ["Hóng drama", "Here for the drama", "吃瓜"],
    hint: ["kéo ghế ngồi hóng, hỏi tập tiếp theo", "pulls up a chair and asks what happens next", "搬凳子围观，追问后续"],
    sample: ["Hóng tập tiếp: 12 tiếng có thắng nổi nồi áp suất 1 tiếng không?", "Waiting for episode 2: can 12 hours beat a 1-hour pressure cooker?", "蹲下集：12小时能赢过高压锅1小时吗？"],
  },
  deep: {
    group: "fun",
    label: ["Triết lý, hơi suy", "Deep, a bit blue", "深夜哲理"],
    hint: ["chiêm nghiệm lúc 2 giờ sáng", "2 a.m. thoughts", "凌晨两点的感悟"],
    sample: ["12 tiếng ninh xương mới trong, có những chuyện lòng cũng phải để lâu mới lắng", "Broth takes 12 hours to clear. Some feelings take longer", "汤要熬12小时才清，有些心事也要很久才沉淀"],
  },
  auntie: {
    group: "fun",
    label: ["Cô chú Facebook", "Facebook auntie", "长辈风"],
    hint: ["hiền, khen thật thà, chúc sức khỏe cả nhà 🌹", "sweet, sincere, wishes the family good health 🌹", "和蔼真诚，祝全家健康 🌹"],
    sample: ["Ninh xương 12 tiếng là có tâm lắm đấy ạ... chúc cả nhà mạnh khỏe nhé 🌼", "So much care in that pot... good health to the whole family 🌼", "熬12小时真用心啊……祝全家身体健康 🌼"],
  },
  ragebait: {
    group: "bold",
    label: ["Rage bait", "Rage bait", "引战"],
    hint: ["ý kiến ngược đời về chuyện vô hại, văng tục nhẹ: “phở đéo cho đường thì vứt”", "an absurd take on something harmless, with mild swearing", "对无伤大雅的事发表离谱观点，带点粗口"],
    sample: ["phở mà nước trong là dở vcl chứ ngon gì", "12h broth is bot behaviour, 4h is plenty", "牛骨熬12小时就是他妈的浪费时间，没味精这汤根本没法喝"],
  },
  npc_bait: {
    group: "bold",
    label: ["Rage bait NPC (xàm)", "NPC rage bait (random)", "NPC 引战（无厘头）"],
    hint: ["nói xàm chẳng liên quan gì tới bài: “Lý do tôi không lấy chồng”", "random lines that have nothing to do with the post", "与作品毫无关系的无厘头发言"],
    sample: ["từ mai tôi gọi con mèo là anh Sáu, chốt", "gonna sleep on the stairs til friday", "我昨天对着鱼露瓶背完了九九乘法表"],
  },
  toxic: {
    group: "bold",
    label: ["Toxic (cà khịa gắt)", "Toxic (sharp sarcasm)", "毒舌"],
    hint: ["khịa thẳng nội dung bài, văng tục nhẹ, không công kích người", "roasts the content with mild swearing, never the person", "吐槽内容，带点粗口，不攻击个人"],
    sample: ["ninh xương 12 tiếng vcl mà húp 5 phút hết sạch thì nấu làm gì", "wtf 12 hours simmering bones for pho, that's not dedication that's wasting gas", "熬12小时的骨头汤，我5分钟吃完，白熬半天，蠢"],
  },
};

export const VOICE_GROUPS: { id: VoiceGroup; label: Text }[] = [
  { id: "everyday", label: ["Gần gũi", "Everyday", "日常"] },
  { id: "fun", label: ["Vui", "Fun", "趣味"] },
  { id: "bold", label: ["Gây chú ý", "Bold", "吸睛"] },
];

const ORDER = Object.keys(VOICES);

export function voiceName(id: string, l: L, fallback = id): string {
  const label = VOICES[id]?.label;
  return label ? l(label[0], label[1], label[2]) : fallback;
}

export function voiceHint(id: string, l: L): string {
  const hint = VOICES[id]?.hint;
  return hint ? l(hint[0], hint[1], hint[2]) : "";
}

export function voiceSample(id: string, l: L): string {
  const sample = VOICES[id]?.sample;
  return sample ? l(sample[0], sample[1], sample[2]) : "";
}

/** Made to provoke: the page then recommends reviewing each comment. */
export function isBold(id: string): boolean {
  return VOICES[id]?.group === "bold";
}

/** The backend's voices, grouped for the pickers; one this page does not know yet goes with the everyday ones. */
export function groupVoices(styles: { id: string; name: string }[]): { id: VoiceGroup; label: Text; styles: { id: string; name: string }[] }[] {
  const place = (id: string) => (ORDER.includes(id) ? ORDER.indexOf(id) : ORDER.length);
  return VOICE_GROUPS.map((group) => ({
    ...group,
    styles: styles.filter((style) => (VOICES[style.id]?.group ?? "everyday") === group.id).sort((a, b) => place(a.id) - place(b.id)),
  })).filter((group) => group.styles.length > 0);
}
