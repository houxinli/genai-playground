# 精读日中词典

`studio.lexicon.lookup_segment(data_dir, text)` 按段落原文顺序返回前 96 个不同的辞书形，略过数字、标点、助词和分词器未识别的词。超过 8192 UTF-8 字节的段落、没有候选词或分词器不可用时，`tokens` 为空。分词和注音共用 Sudachi Core 及互斥锁，查 SQLite 前释放锁。正文和查询词均留在本机。

- `text` 保留句中词形，含连续的常见活用结尾，如「走りました」。
- `lemma` 和 `reading` 是辞书形及其平假名，如「走る」「はしる」。`pos` 是中文词性。
- `meaning` 是最多三条、合计最多 100 字的参考释义。辞书形和规范写法都参与匹配，读音和词性须一致，按词典优先级选择，同分优先辞书形。词义没有根据上下文消歧。无匹配、词库缺失或损坏时留空，界面应明确显示「暂无释义」。
- 面板应展示 `source`，链接至 `source_url` 的完整署名，另以 `license_url` 链接 CC BY-SA 4.0。外链不携带段落或词条参数。

## 重建

在已安装 Studio 依赖的环境中，从 `apps/translation-studio` 运行以下命令。只从固定版本获取公开数据。也可直接使用已有的四个文件，从构建命令开始。

```sh
src=$(mktemp -d)
rev=v2026.08.11-zh.4
archive=jitendex-yomitan-zh-full-review-dedup-20260927.zip
raw=https://raw.githubusercontent.com/greyindex/jitendex-yomitan-zh/$rev
curl -fLsS "https://github.com/greyindex/jitendex-yomitan-zh/releases/download/$rev/$archive" -o "$src/$archive"
curl -fLsS "$raw/reports/2026-09-27/uncertain.csv" -o "$src/uncertain.csv"
curl -fLsS "$raw/NOTICE.md" -o "$src/NOTICE.md"
curl -fLsS "$raw/LICENSE" -o "$src/LICENSE"
python -m deploy.build_lexicon "$src" "$src/lexicon.sqlite3"
sqlite3 -readonly "$src/lexicon.sqlite3" 'PRAGMA quick_check; SELECT count(*) FROM words;'
```

构建器在解析前核对全部 SHA-256，跳过 uncertain.csv 中存疑的 JMdict ID，过滤古语、废语、罕用及粗俗标签，提取中文释义并建立索引。该版本生成 302,540 组词形、读音和词性。部署只需将成品作为普通文件放到 `STUDIO_DATA_DIR/lexicon.sqlite3`，运行时只读。更新时先把新文件放在同目录临时路径，再原子重命名，避免原地改写。下载件和数据库均不入 Git。

## 署名和许可

[greyindex 的非官方 Jitendex 中文版](https://github.com/greyindex/jitendex-yomitan-zh/releases/tag/v2026.08.11-zh.4) 采用机器翻译及模型校订。上游 Jitendex © Stephen Kraus 2023–2026，含 Electronic Dictionaries Research Group 的 JMdict 数据。本衍生词库筛选、节选、重排释义，不含例句，沿用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。完整[署名](https://github.com/greyindex/jitendex-yomitan-zh/blob/v2026.08.11-zh.4/NOTICE.md)、许可、index.json 上游署名和修改说明均在数据库 `credits` 表中。
