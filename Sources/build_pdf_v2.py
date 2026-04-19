#!/usr/bin/env python3
"""
Combine Obsidian notes into a single markdown file for PDF generation.
V2: Better table handling, cleaner layout.
"""

import re
import os

VAULT = "/Users/dingsen2/Documents/sds-obsidian"

NOTES = [
    ("Sources/KVDPU 全流程对比 -- vLLM+LMCache vs KVDPU (AI draft).md", "全流程对比"),
    ("vLLM 存储侧接口阅读笔记 -- PUT GET Prefix.md", "vLLM 存储侧接口阅读笔记"),
    ("LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向.md", "LMCache 存储侧阅读笔记"),
    ("Sources/KVDPU V1 Simulator API Schema.md", "KVDPU V1 API Schema"),
    ("Sources/KVDPU V1 Simulator API 实例.md", "KVDPU V1 API 实例"),
    ("KVDPU 基本假设 -- 用REQUEST换掉完整索引.md", "KVDPU 基本假设"),
]

def slugify(text):
    text = text.lower().strip()
    text = re.sub(r'[^\w\s\u4e00-\u9fff-]', '', text)
    text = re.sub(r'\s+', '-', text)
    text = re.sub(r'-+', '-', text)
    return text.strip('-')

def convert_wikilinks(content):
    def replace_wikilink(match):
        full = match.group(1)
        display = match.group(3) if match.group(3) else full
        if '#' in full:
            _, section = full.split('#', 1)
            anchor = slugify(section)
            return f'[{display}](#{anchor})'
        else:
            for _, title in NOTES:
                if full in title or title in full:
                    return f'[{display}](#{slugify(title)})'
            # Clean up unresolved links
            clean = re.sub(r'\s*\(AI draft\)', '', full)
            for _, title in NOTES:
                if clean in title or title in clean:
                    return f'[{display}](#{slugify(title)})'
            return f'**{display}**'

    content = re.sub(r'\[\[([^\]|]+?)(\|([^\]]+?))?\]\]', replace_wikilink, content)
    return content

def strip_frontmatter(content):
    if content.startswith('---'):
        end = content.find('---', 3)
        if end != -1:
            content = content[end + 3:].lstrip('\n')
    return content

def strip_warnings(content):
    lines = content.split('\n')
    return '\n'.join(l for l in lines
                     if '⚠️' not in l
                     and not l.strip().startswith('> AI 草稿在'))

def build_toc():
    toc = "# KVDPU 全流程文档 {#目录}\n\n"
    toc += "> 本文汇总了 KVDPU 项目的核心笔记：vLLM/LMCache 的接口分析、KVDPU V1 的 API 设计、以及全流程对比。\n\n"
    toc += "## 目录\n\n"
    for i, (_, title) in enumerate(NOTES, 1):
        toc += f"{i}. [{title}](#{slugify(title)})\n"
    toc += "\n\\newpage\n\n"
    return toc

def main():
    combined = build_toc()

    for idx, (note_file, note_title) in enumerate(NOTES):
        filepath = os.path.join(VAULT, note_file)
        with open(filepath, 'r') as f:
            content = f.read()

        content = strip_frontmatter(content)
        content = strip_warnings(content)

        # Add note title as top-level heading
        content = f"# {note_title}\n\n" + content

        # Remove duplicate first headings
        lines = content.split('\n')
        seen = False
        filtered = []
        for line in lines:
            if line.strip() == f"# {note_title}":
                if not seen:
                    seen = True
                    filtered.append(line)
                else:
                    continue
            else:
                filtered.append(line)
        content = '\n'.join(filtered)

        # Demote headings in embedded notes: # → ##, ## → ###, etc.
        # (except the note title which stays as #)
        lines = content.split('\n')
        result = []
        first_h1 = True
        for line in lines:
            if re.match(r'^#+ ', line):
                if line.startswith('# ') and first_h1:
                    first_h1 = False
                    result.append(line)
                elif line.startswith('# '):
                    result.append('#' + line)  # # → ##
                else:
                    result.append('#' + line)  # ## → ###, etc.
            else:
                result.append(line)
        content = '\n'.join(result)

        content = convert_wikilinks(content)

        # Add back-to-TOC at end of each note
        content += f"\n\n[↑ 回到目录](#目录)\n\n\\newpage\n\n"

        combined += content

    output = os.path.join(VAULT, "Sources/kvdpu_combined_v2.md")
    with open(output, 'w') as f:
        f.write(combined)
    print(f"Written to {output} ({len(combined)} chars)")

if __name__ == '__main__':
    main()
