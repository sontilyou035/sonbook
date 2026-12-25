# ZipVoice 文本规整：读出数字并给顿号加停顿

使用者发现 ZipVoice 标准听书里日期“2025年12月25日”、温度“3.5℃”、时长“15分钟”都没有读出来，而“AI、long COVID”被读成连在一起的“ailong”。

原因：

- Kokoro 有中文数字/日期规则 FST，ZipVoice 没有；原规整只把 `℃` 换成了“摄氏度”，把 `%`/单位等符号换成汉字，却留下阿拉伯数字，ZipVoice 前端会跳过数字。
- ZipVoice C++ 自身会按标点切句，但会把短句合并，并直接拼接生成结果，不在标点处插入静音；`、` 因此听不出来。

决定：

1. 在共享的 `normalize_text` 中把数字读成中文：四位年份逐位（2025年 -> 二零二五年），其余用 cn2an 的基数/小数读法（15分钟 -> 十五分钟，3.5℃ -> 三点五摄氏度）；依赖记为 `cn2an==0.5.24`。
2. ZipVoice provider 在送到模型前按 `、` 切成若干块，逐块合成，块之间插入 200 ms 静音。其他标点的停顿行为不变；这个 200 ms 值写入 provider identity，旧缓存会失效。
3. ZipVoice 的英文词典缺少 `COVID`，导致 “long COVID” 只落下 “long”。provider 额外加载 [src/sonbook/lexicon-sonbook-en.txt](../../src/sonbook/lexicon-sonbook-en.txt)（`covid || kˈ o ʊ v ɪ d`）；词表哈希也进入 identity，改词表会使缓存失效。这个修复用自定义词典而不是把 COVID 拼成字母，保留英文单词读法。
4. 因数字规整也会影响 Kokoro，两个 provider 都使用新的中文读数；标准试听书需重生成，主书继续暂停。

代价/观察：数字在英文缩写中的读法也变成中文（SARS-CoV-2 的 2 读二，2MAD 的 2 读二），所有数字的读法不再交给引擎的 FST/英文词表。本地 faster-whisper 验证：日期和温度在标准书里能被识别；`AI、long COVID` 在 “AI” 后检测到约 0.2–0.4 s 静音。补上 COVID 词典后，直接样例能被识别为 “long COVID”，但 ASR 对英文短语的转写仍不稳定，最终读音需要听感确认。英文小词表只补了 COVID；其他词典缺失的英文术语（如 Codex/DeepSeek 等）仍可能需要继续补。尚未对其他标点（逗号、分号）做强制停顿。
