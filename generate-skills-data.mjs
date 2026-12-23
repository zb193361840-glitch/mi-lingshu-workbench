import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url));
const codexSkillsRoot = "/home/mi/.codex/skills";
const codexSystemSkillsRoot = path.join(codexSkillsRoot, ".system");
const skillSource = { label: "Codex 技能", shortLabel: "Codex" };

function canonicalSkillName(name) {
  return String(name || "").trim().toLowerCase().replace(/[\s_]+/g, "-");
}

function walkSkillFiles(directory, files = []) {
  if (!fs.existsSync(directory)) return files;
  const entries = fs.readdirSync(directory, { withFileTypes: true })
    .sort((left, right) => left.name.localeCompare(right.name, "zh-CN"));
  for (const entry of entries) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isDirectory() && entry.name !== ".git" && entry.name !== ".removed") {
      walkSkillFiles(fullPath, files);
    } else if (entry.isFile() && entry.name === "SKILL.md") {
      files.push(fullPath);
    }
  }
  return files;
}

function parseFrontmatter(markdown) {
  const match = markdown.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!match) return {};

  const lines = match[1].split(/\r?\n/);
  const data = {};
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const pair = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!pair) continue;

    const key = pair[1];
    const value = pair[2].trim();
    if ([">", ">-", "|", "|-"].includes(value)) {
      const block = [];
      while (index + 1 < lines.length && /^\s+/.test(lines[index + 1])) {
        block.push(lines[index + 1].trim());
        index += 1;
      }
      data[key] = block.join(" ").replace(/\s+/g, " ").trim();
    } else {
      data[key] = value.replace(/^["']|["']$/g, "");
    }
  }
  return data;
}

function displayPath(filePath) {
  return filePath
    .replace("/home/mi", "~");
}

function categoryFor(skill) {
  const text = `${skill.name} ${skill.description} ${skill.filePath}`.toLowerCase();
  if (skill.filePath.startsWith(`${codexSystemSkillsRoot}${path.sep}`) || /skill-(creator|installer)|openai-docs|review-agent/.test(text)) return "system";
  if (/novel|小说|sumeru|image|图片|persona|pua|structured|写作|创作/.test(text)) return "creative";
  if (/测试|test|xts|cts|gts|vts|perf|stability|stress|analyzer/.test(text)) return "test";
  if (/audio|video|player|media|codec|ffmpeg|vlc|ijk|播放|视频|音频|display|画面|dolby|dts|media-probe/.test(text)) return "media";
  if (/compile|build|gerrit|git|patch|code|clang|crash|porting|adapter|编译|构建|代码|移植|适配/.test(text)) return "develop";
  if (/adb|device|unlock|flash|deploy|设备|解锁|刷机|部署/.test(text)) return "ops";
  if (/jira|feishu|飞书|wiki|知识库|文档|doc|download|下载|log|日志|report|报告|behavior|用户行为/.test(text)) return "data";
  return "other";
}

function rarityFor(skill) {
  const text = `${skill.name} ${skill.type} ${skill.filePath}`.toLowerCase();
  if (skill.type === "agent" || /flow|router|agent|diagnosis|analysis|analyze|fix|workflow|skill-creator/.test(text)) return "core";
  if (/subskills|util|helper|installer|download|probe|flasher|connector|format|pdf|echo/.test(text)) return "support";
  return "common";
}

function tagsFor(skill) {
  const triggerMatch = skill.description.match(/触发(?:词|条件)[:：]([^。\n]+)/);
  if (triggerMatch) {
    const tags = triggerMatch[1]
      .split(/[、，,/；;|]+/)
      .map((tag) => tag.trim().replace(/^["'“”]|["'“”]$/g, ""))
      .filter((tag) => tag && tag.length <= 18);
    if (tags.length) return [...new Set(tags)].slice(0, 4);
  }

  const fallback = {
    system: ["Codex", "系统能力"],
    test: ["测试", "诊断"],
    data: ["协作", "分析"],
    media: ["多媒体", "播放"],
    develop: ["研发", "工程"],
    ops: ["设备", "部署"],
    creative: ["创作", "内容"],
    other: ["工具", "效率"],
  };
  return fallback[skill.category];
}

function cleanSummaryText(value) {
  return String(value || "")
    .replace(/^[#/*>\s-]+/, "")
    .replace(/`{1,3}/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 180);
}

function leadingDescription(content) {
  const lines = content.split(/\r?\n/);
  const descriptions = [];
  let inBlockComment = false;
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#!")) continue;
    if (line.startsWith('"""') || line.startsWith("'''")) {
      const marker = line.slice(0, 3);
      const inline = cleanSummaryText(line.slice(3).replace(new RegExp(`${marker}.*$`), ""));
      if (inline) return inline;
      for (const nextLine of lines.slice(lines.indexOf(rawLine) + 1)) {
        const candidate = cleanSummaryText(nextLine.replace(new RegExp(`${marker}.*$`), ""));
        if (candidate) return candidate;
        if (nextLine.includes(marker)) break;
      }
      continue;
    }
    if (line.startsWith("/*")) inBlockComment = !line.includes("*/");
    const comment = cleanSummaryText(line.replace(/\*\/$/, ""));
    if (line.startsWith("#") || line.startsWith("//") || line.startsWith("*") || inBlockComment) {
      if (comment) descriptions.push(comment);
      if (line.includes("*/")) inBlockComment = false;
      continue;
    }
    break;
  }
  return descriptions[0] || "";
}

function inferredPurpose(content, name, skillName, language) {
  const documented = leadingDescription(content);
  if (documented) return documented;
  const lower = `${name} ${skillName}`.toLowerCase();
  const purposes = [
    [/compile|build|cmake|make/, "完成编译构建，并检查构建结果。"],
    [/deploy|install|setup/, "完成组件部署或环境安装。"],
    [/test|stress|stability|verify|check/, "执行测试或检查，并汇总结果。"],
    [/capture|collect|trace|log/, "采集日志、Trace 或现场数据。"],
    [/download|fetch|sync/, "下载、同步或整理所需文件。"],
    [/analy|report|diagnos/, "解析输入数据并输出分析结果。"],
    [/generate|create|render/, "生成配置、清单或交付数据。"],
    [/flash|burn|unlock/, "准备或执行设备刷机相关流程。"],
    [/jira|issue/, "调用 Jira 接口并处理返回数据。"],
    [/adb|device|android/, "执行 Android 设备调试任务。"],
    [/ffmpeg|media|video|audio/, "处理多媒体数据并输出结果。"],
  ];
  const matched = purposes.find(([pattern]) => pattern.test(lower));
  return matched?.[1] || `完成 ${skillName} 中的${language ? ` ${language} ` : ""}脚本任务。`;
}

function inferredFlow(content) {
  const functionNames = [
    ...content.matchAll(/(?:^|\n)\s*(?:async\s+)?def\s+([A-Za-z_]\w*)/g),
    ...content.matchAll(/(?:^|\n)\s*(?:async\s+)?function\s+([A-Za-z_$][\w$]*)/g),
    ...content.matchAll(/(?:^|\n)\s*(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(/g),
    ...content.matchAll(/(?:^|\n)\s*(?:function\s+)?([A-Za-z_]\w*)\s*\(\)\s*\{/g),
  ]
    .map((match) => match[1])
    .filter((name, index, names) => name && names.indexOf(name) === index && !/^(_|main$|usage$|help$)/i.test(name))
    .slice(0, 2);
  const steps = [];
  if (/argparse|sys\.argv|process\.argv|getopts|getenv|environ|param\(/i.test(content)) steps.push("解析参数与运行环境");
  if (/read|load|fetch|download|curl|wget|open\(|Path\(|adb\b/i.test(content)) steps.push("读取输入或所需数据");
  steps.push(functionNames.length ? `执行 ${functionNames.join("、")} 核心处理` : "执行脚本核心逻辑");
  if (/check|verify|assert|validate|raise |exit 1|throw /i.test(content)) steps.push("校验执行结果");
  if (/write|save|print|echo|console\.log|json\.dump|return /i.test(content)) steps.push("输出或保存结果");
  return [...new Set(steps)].slice(0, 5).join(" → ");
}

const scriptExtensions = new Set([".sh", ".bash", ".py", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".rb", ".pl"]);
const scriptDirectoryExclusions = new Set([".git", ".removed", "__pycache__", "node_modules", "dist", "build", "coverage", ".cache"]);

function collectSkillScripts(skill, skillId) {
  const skillDirectory = path.dirname(skill.filePath);
  const scripts = [];

  function walk(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const fullPath = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        if (!scriptDirectoryExclusions.has(entry.name)) walk(fullPath);
        continue;
      }
      if (!entry.isFile() || !scriptExtensions.has(path.extname(entry.name).toLowerCase())) continue;
      const stats = fs.statSync(fullPath);
      if (stats.size > 2 * 1024 * 1024) continue;
      const content = fs.readFileSync(fullPath, "utf8");
      let executable = false;
      try {
        fs.accessSync(fullPath, fs.constants.X_OK);
        executable = true;
      } catch {}
      scripts.push({
        id: crypto.createHash("sha256").update(`${skillId}\0${fullPath}`).digest("hex").slice(0, 12),
        skillId,
        skillName: skill.name,
        name: path.relative(skillDirectory, fullPath),
        language: path.extname(entry.name).slice(1).toLowerCase(),
        sourcePath: displayPath(fullPath),
        source: skill.source,
        category: skill.category,
        executable,
        size: stats.size,
        purpose: inferredPurpose(content, path.basename(fullPath), skill.name, path.extname(entry.name).slice(1).toLowerCase()),
        flow: inferredFlow(content),
      });
    }
  }

  walk(skillDirectory);
  return scripts.sort((left, right) => left.name.localeCompare(right.name, "zh-CN"));
}

const records = [];
for (const filePath of walkSkillFiles(codexSkillsRoot)) {
  const metadata = parseFrontmatter(fs.readFileSync(filePath, "utf8"));
  const relativePath = path.relative(codexSkillsRoot, filePath).replace(/\/SKILL\.md$/, "");
  const name = metadata.name || path.basename(relativePath);
  const content = fs.readFileSync(filePath);
  const skill = {
    name,
    canonicalName: canonicalSkillName(name),
    description: (metadata.description || "").replace(/\s+/g, " ").trim(),
    type: metadata.type || "skill",
    source: skillSource.label,
    sourceShort: skillSource.shortLabel,
    sourcePath: displayPath(filePath),
    relativePath,
    filePath,
    contentHash: crypto.createHash("sha256").update(content).digest("hex"),
  };
  skill.category = categoryFor(skill);
  skill.rarity = rarityFor(skill);
  skill.tags = tagsFor(skill);
  records.push(skill);
}

const exactRecords = new Set();
const dedupedRecords = records.filter((skill) => {
  const key = `${skill.canonicalName}\0${skill.contentHash}`;
  if (exactRecords.has(key)) return false;
  exactRecords.add(key);
  return true;
});

const uniqueByName = new Map();
for (const skill of dedupedRecords) {
  const key = skill.canonicalName;
  const existing = uniqueByName.get(key);
  const existingDepth = existing ? existing.relativePath.split(path.sep).length : Number.POSITIVE_INFINITY;
  const candidateDepth = skill.relativePath.split(path.sep).length;
  if (!existing || candidateDepth < existingDepth || (candidateDepth === existingDepth && skill.relativePath.localeCompare(existing.relativePath, "zh-CN") < 0)) {
    uniqueByName.set(key, skill);
  }
}

const usedSkillIds = new Set();
const selectedSkills = [...uniqueByName.values()];
const skills = selectedSkills
  .map((skill) => {
    const baseId = canonicalSkillName(skill.name).replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || skill.name;
    let id = baseId;
    let suffix = 2;
    while (usedSkillIds.has(id)) id = `${baseId}-${suffix++}`;
    usedSkillIds.add(id);
    return {
      id,
      name: skill.name,
      description: skill.description || "该技能未提供描述。",
      type: skill.type,
      category: skill.category,
      rarity: skill.rarity,
      tags: skill.tags,
      source: skill.source,
      sourceShort: skill.sourceShort,
      sourcePath: skill.sourcePath,
      sourceCount: dedupedRecords.filter((record) => record.canonicalName === skill.canonicalName).length,
    };
  })
  .sort((left, right) => left.category.localeCompare(right.category) || left.name.localeCompare(right.name, "zh-CN"));

const skillIdsByName = new Map(skills.map((skill) => [skill.name, skill.id]));
const scripts = selectedSkills.flatMap((skill) => collectSkillScripts(skill, skillIdsByName.get(skill.name)));

const output = {
  generatedAt: new Date().toISOString(),
  sourceRoot: displayPath(codexSkillsRoot),
  installCount: dedupedRecords.length,
  uniqueCount: skills.length,
  duplicateCount: records.length - dedupedRecords.length,
  sourceCount: 1,
  scriptCount: scripts.length,
  skills,
  scripts,
};

const dataScript = `window.CODEX_SKILL_MANIFEST = ${JSON.stringify(output, null, 2)};\nwindow.CODEX_SKILLS = window.CODEX_SKILL_MANIFEST.skills;\n`;
const outputPath = path.join(scriptDirectory, "skills-data.js");
const temporaryOutputPath = `${outputPath}.tmp`;
fs.writeFileSync(temporaryOutputPath, dataScript);
fs.renameSync(temporaryOutputPath, outputPath);

console.log(`Generated ${skills.length} unique skills from ${dedupedRecords.length} retained skill files; removed ${records.length - dedupedRecords.length} exact duplicates.`);
