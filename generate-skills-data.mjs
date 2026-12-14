import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url));

const roots = [
  { label: "系统内置", shortLabel: "SYSTEM", priority: 0, path: "/home/mi/.codex/skills/.system" },
  { label: "用户技能", shortLabel: "USER", priority: 1, path: "/home/mi/.codex/skills" },
  { label: "工作区技能", shortLabel: "WORKSPACE", priority: 2, path: "/home/mi/develop/code/lite/ijkplayer/.agents/skills" },
  { label: "插件技能", shortLabel: "PLUGIN", priority: 3, path: "/home/mi/.codex/plugins/cache/mitv-av-skills/mitv-video-skills/0.0.241/skills" },
  { label: "用户代理技能", shortLabel: "AGENTS", priority: 4, path: "/home/mi/.agents/skills" },
];

const preferredSkillFiles = new Map([
  ["feishu", path.join(scriptDirectory, "..", ".agents", "skills", "feishu", "SKILL.md")],
]);

const retiredSkillNames = new Set(["echo", "media-player-diagnosis"]);

function canonicalSkillName(name) {
  return String(name || "").trim().toLowerCase().replace(/[\s_]+/g, "-");
}

function walkSkillFiles(directory, files = [], rootExclusions = new Set(), isRoot = true) {
  if (!fs.existsSync(directory)) return files;
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const fullPath = path.join(directory, entry.name);
    const skippedRootDirectory = isRoot && rootExclusions.has(entry.name);
    if (entry.isDirectory() && entry.name !== ".git" && entry.name !== ".removed" && !skippedRootDirectory) {
      walkSkillFiles(fullPath, files, rootExclusions, false);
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
    .replace("/home/mi/develop/code/lite/ijkplayer", "<workspace>")
    .replace("/home/mi", "~");
}

function categoryFor(skill) {
  const text = `${skill.name} ${skill.description} ${skill.filePath}`.toLowerCase();
  if (skill.root.shortLabel === "SYSTEM" || /skill-(creator|installer)|openai-docs|review-agent/.test(text)) return "system";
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

const records = [];
for (const root of roots) {
  const rootExclusions = root.label === "用户技能" ? new Set([".system"]) : new Set();
  for (const filePath of walkSkillFiles(root.path, [], rootExclusions)) {
    const metadata = parseFrontmatter(fs.readFileSync(filePath, "utf8"));
    const relativePath = path.relative(root.path, filePath).replace(/\/SKILL\.md$/, "");
    const name = metadata.name || path.basename(relativePath);
    const canonicalName = canonicalSkillName(name);
    if (retiredSkillNames.has(canonicalName)) continue;
    const content = fs.readFileSync(filePath);
    const skill = {
      name,
      canonicalName,
      description: (metadata.description || "").replace(/\s+/g, " ").trim(),
      type: metadata.type || "skill",
      source: root.label,
      sourceShort: root.shortLabel,
      sourcePath: displayPath(filePath),
      relativePath,
      root,
      filePath,
      contentHash: crypto.createHash("sha256").update(content).digest("hex"),
    };
    skill.category = categoryFor(skill);
    skill.rarity = rarityFor(skill);
    skill.tags = tagsFor(skill);
    records.push(skill);
  }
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
  if (!existing || skill.root.priority < existing.root.priority) {
    uniqueByName.set(key, skill);
  }
}
for (const [name, filePath] of preferredSkillFiles) {
  const preferred = dedupedRecords.find((skill) => skill.canonicalName === name && skill.filePath === filePath);
  if (preferred) uniqueByName.set(name, preferred);
}

const usedSkillIds = new Set();
const skills = [...uniqueByName.values()]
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

const output = {
  generatedAt: new Date().toISOString(),
  installCount: dedupedRecords.length,
  uniqueCount: skills.length,
  duplicateCount: records.length - dedupedRecords.length,
  sourceCount: roots.filter((root) => fs.existsSync(root.path)).length,
  skills,
};

const dataScript = `window.CODEX_SKILL_MANIFEST = ${JSON.stringify(output, null, 2).replace(/<\/script/gi, "<\\/script")};\nwindow.CODEX_SKILLS = window.CODEX_SKILL_MANIFEST.skills;\n`;
const indexPath = path.join(scriptDirectory, "index.html");
const indexSource = fs.readFileSync(indexPath, "utf8");
const dataStart = indexSource.indexOf("<!-- CODEX_SKILLS_DATA_BEGIN -->");
const dataEnd = indexSource.indexOf("<!-- CODEX_SKILLS_DATA_END -->");
if (dataStart < 0 || dataEnd < dataStart) {
  throw new Error("CODEX_SKILLS_DATA markers are missing from index.html");
}
const embeddedScript = [
  "<!-- CODEX_SKILLS_DATA_BEGIN -->",
  "<script>",
  dataScript.trimEnd(),
  "</script>",
  "<!-- CODEX_SKILLS_DATA_END -->",
].join("\n");

fs.writeFileSync(
  indexPath,
  `${indexSource.slice(0, dataStart)}${embeddedScript}${indexSource.slice(dataEnd + "<!-- CODEX_SKILLS_DATA_END -->".length)}`,
);

console.log(`Generated ${skills.length} unique skills from ${dedupedRecords.length} retained skill files; removed ${records.length - dedupedRecords.length} exact duplicates.`);
