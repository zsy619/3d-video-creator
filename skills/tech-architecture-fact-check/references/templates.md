# 调研交付模板：三态事实清单、代码库流水线映射表、专名与单位等价表

> 配套校验：`scripts/claim_ledger_check.py`。

## 1. 三态事实清单（Claim Ledger）

状态只允许三种：`verified` / `inferred` / `conceptual`。查不到依据的主张不要写成第四种状态，直接删除或降为 `conceptual` 并披露。
`verified` 条目填写来源文本快照 `sha256`（对本地保存的来源文本/PDF 抽取文本计算）与 `recheckBy`（建议 +90 天）。

| 编号 | 所属系统/模块 | 主张内容与精确数字 | 空间位置或代码路径 | 运动或流向 | 一手出处与定位（URL） | 来源快照 sha256 | 快照文件 | recheckBy | coverage | 状态 | 3D/旁白披露要求 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C01 | <模块> | <主张与数字> | <上下内外前后 / src/...> | <进出/冷热/读写> | <文档名 + 章节/页/图 + URL> | <64 位十六进制> | <sources/C01.txt> | 2027-03-31 | S01,S03 | verified | 可直述 |
| C02 | <模块> | <合理推断> | <位置> | <流向> | <依据的一手条目> | — | | 2027-03-31 | S05 | inferred | 旁白加「通常/大约」 |
| K01 | 教学示意 | <示意内容> | — | — | — | — | | | S07 | conceptual | 角标「××示意」，与写实结构区分 |

等价 JSON（同一校验脚本可读）：

```json
{
  "claims": [
    {"id": "C01", "statement": "<主张>", "status": "verified", "source": "<URL>",
     "snapshot": "sources/C01.txt", "sha256": "<64 hex>", "recheckBy": "2027-03-31",
     "coverage": ["S01", "S03"], "disclosure": "可直述"}
  ]
}
```

校验与填哈希：

```bash
python3 scripts/claim_ledger_check.py research/fact_sheet.md --sources-dir research/sources --check-files --report qa/ledger_check.json
python3 scripts/claim_ledger_check.py --hash research/sources/*.txt      # 计算快照 sha256 供填入
```

- 退出码：0 无 ERROR；1 有 ERROR（`--strict` 时 WARN 也返回 1）；2 输入错误。
- `--strict-sha`：verified 缺 sha256 记为 ERROR（新项目建议开启；历史清单默认只 WARN）。
- `coverage`：该主张被哪些镜头/分镜编号使用，供制作阶段逐镜核对。

## 2. 代码库流水线映射表（Repo Pipeline Map，软件/Agent 选题必交）

- 仓库：`<owner>/<repo>`　版本/Commit：`<tag 或 sha>`　锁定日期：`YYYY-MM-DD`
- 一句话本质：`<它本质是一个……>`
- 入口调用链：`<bin/cli → src/index.ts → ...>`

输入样例（真实、极简）：

```text
<原始输入>
```

输出样例：

```text
<最终输出>
```

| 顺序 | 阶段名 | 源码路径 | 核心函数/入口 | 该阶段样例的原地变形 | 数据形态（输入/中间/输出） | 关联 Claim | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 解析 | src/parser.ts | parse() | <样例从 A 变成 B> | 输入 | C01 | verified |
| 2 | <阶段> | src/<file> | <fn> | <变形> | 中间 | C02 | verified |
| 3 | 生成 | src/generator.ts | generate() | <变形> | 输出 | C03 | verified |

要求：阶段顺序与源码路径必须来自实查源码；样例逐阶段变形要能直接画成「同一份样例原地变形」动画；推断的阶段标 `inferred`。

## 3. 专名与单位等价表（配音与 ASR 复用）

| 写法 | 建议读法（tts） | 常见 ASR 等价写法（aliases） | 备注 |
| --- | --- | --- | --- |
| H100 | H 一百 | H100 / H 100 | |
| SXM5 | S X M 五 | SXM-5 / SX-M | |
| PCIe | P C I E | PCIE / pci-e | 不与 SXM 参数混用 |
| 54V | 五十四伏 | 54伏 / 五十四V | |
| 1.25x | 一点二五倍 | | 变速时间基：t / 1.25 |

`aliases` 列可直接作为 `cues.json` 中对应短语的 `aliases`，减少 ASR 同音误识导致的 cue 未命中。
