#!/usr/bin/env python3
"""
Combine Obsidian notes into a single markdown file for PDF generation.
Converts [[wikilinks#section]] to internal PDF anchors.
"""

import re
import os

VAULT = "/Users/dingsen2/Documents/sds-obsidian"

# Notes in order
NOTES = [
    ("Sources/KVDPU 全流程对比 -- vLLM+LMCache vs KVDPU (AI draft).md", "全流程对比"),
    ("vLLM 存储侧接口阅读笔记 -- PUT GET Prefix.md", "vLLM 存储侧接口阅读笔记"),
    ("LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向.md", "LMCache 存储侧阅读笔记"),
    ("Sources/KVDPU V1 Simulator API Schema.md", "KVDPU V1 API Schema"),
    ("Sources/KVDPU V1 Simulator API 实例.md", "KVDPU V1 API 实例"),
    ("KVDPU 基本假设 -- 用REQUEST换掉完整索引.md", "KVDPU 基本假设"),
]

def slugify(text):
    """Convert heading text to a pandoc-compatible anchor ID."""
    text = text.lower().strip()
    # Remove special chars but keep Chinese, alphanumeric, spaces, hyphens
    text = re.sub(r'[^\w\s\u4e00-\u9fff-]', '', text)
    text = re.sub(r'\s+', '-', text)
    text = re.sub(r'-+', '-', text)
    text = text.strip('-')
    return text

def make_note_anchor(note_title):
    """Create anchor for note title (used as top-level heading)."""
    return slugify(note_title)

def convert_wikilinks(content, note_anchors):
    """Convert [[Note#Section]] and [[Note]] to [text](#anchor)."""

    def replace_wikilink(match):
        full = match.group(1)
        display = match.group(3) if match.group(3) else full

        if '#' in full:
            note_part, section_part = full.split('#', 1)
            # Try to find the section anchor
            anchor = slugify(section_part)
            return f'[{display}](#{anchor})'
        else:
            # Link to note title
            note_part = full
            for note_file, note_title in NOTES:
                # Match by note title or filename
                fname = os.path.splitext(os.path.basename(note_file))[0]
                # Remove (AI draft) suffix for matching
                fname_clean = re.sub(r'\s*\(AI draft\)\s*', '', fname)
                if note_part == fname_clean or note_part == note_title or note_part in fname:
                    anchor = make_note_anchor(note_title)
                    return f'[{display}](#{anchor})'
            # Not found in our notes, just show as text
            return f'**{display}**'

    # Match [[...]] and [[...|display]]
    content = re.sub(r'\[\[([^\]|]+?)(\|([^\]]+?))?\]\]', replace_wikilink, content)
    return content

def strip_frontmatter(content):
    """Remove YAML frontmatter."""
    if content.startswith('---'):
        end = content.find('---', 3)
        if end != -1:
            content = content[end + 3:].lstrip('\n')
    return content

def strip_ai_warning(content):
    """Remove AI draft warning lines."""
    lines = content.split('\n')
    filtered = []
    for line in lines:
        if '⚠️' in line and 'AI 一次性生成' in line:
            continue
        if line.strip().startswith('> AI 草稿在'):
            continue
        filtered.append(line)
    return '\n'.join(filtered)

def add_back_to_toc(content):
    """Add a back-to-TOC link before each top-level heading (except the first)."""
    lines = content.split('\n')
    result = []
    heading_count = 0
    for line in lines:
        if re.match(r'^# ', line):
            heading_count += 1
            if heading_count > 1:
                result.append('')
                result.append('\\hfill [↑ 回到目录](#目录){.toc-back}')
                result.append('')
                result.append('---')
                result.append('')
        result.append(line)
    return '\n'.join(result)

def build_toc(notes):
    """Build a table of contents with links."""
    toc = "# 目录 {#目录}\n\n"
    for i, (_, title) in enumerate(notes, 1):
        anchor = make_note_anchor(title)
        toc += f"{i}. [{title}](#{anchor})\n"
    toc += "\n---\n\n"
    return toc

def main():
    combined = ""
    note_anchors = {}

    # Build anchor map
    for note_file, note_title in NOTES:
        note_anchors[note_title] = make_note_anchor(note_title)

    # Build TOC
    combined += build_toc(NOTES)

    # Process each note
    for note_file, note_title in NOTES:
        filepath = os.path.join(VAULT, note_file)
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()

        content = strip_frontmatter(content)
        content = strip_ai_warning(content)

        # Replace the first heading with the note title (standardized)
        # Or prepend a top-level heading
        content = f"# {note_title}\n\n" + content

        # Remove duplicate top-level headings that might exist
        lines = content.split('\n')
        seen_title = False
        filtered = []
        for line in lines:
            if line.strip() == f"# {note_title}":
                if not seen_title:
                    seen_title = True
                    filtered.append(line)
                else:
                    continue  # skip duplicate
            else:
                filtered.append(line)
        content = '\n'.join(filtered)

        content = convert_wikilinks(content, note_anchors)
        combined += content + "\n\n\\newpage\n\n"

    # Add back-to-TOC links
    combined = add_back_to_toc(combined)

    output_path = os.path.join(VAULT, "Sources/kvdpu_combined.md")
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(combined)

    print(f"Combined markdown written to {output_path}")
    print(f"Total length: {len(combined)} chars")

if __name__ == '__main__':
    main()
