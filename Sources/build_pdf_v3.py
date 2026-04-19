#!/usr/bin/env python3
"""
V3 fixed: Convert wikilinks to proper internal PDF links using pandoc's actual anchor IDs.
"""
import re, os, subprocess

VAULT = "/Users/dingsen2/Documents/sds-obsidian"

NOTES = [
    ("Sources/KVDPU 全流程对比 -- vLLM+LMCache vs KVDPU (AI draft).md", "全流程对比"),
    ("vLLM 存储侧接口阅读笔记 -- PUT GET Prefix.md", "vLLM 存储侧接口阅读笔记"),
    ("LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向.md", "LMCache 存储侧阅读笔记"),
    ("Sources/KVDPU V1 Simulator API Schema.md", "KVDPU V1 API Schema"),
    ("Sources/KVDPU V1 Simulator API 实例.md", "KVDPU V1 API 实例"),
    ("KVDPU 基本假设 -- 用REQUEST换掉完整索引.md", "KVDPU 基本假设"),
]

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

def pandoc_slugify(text):
    """Approximate pandoc's heading ID generation."""
    text = text.lower().strip()
    # Remove formatting chars
    text = re.sub(r'[`*_]', '', text)
    # Replace spaces and special chars
    text = re.sub(r'[^\w\u4e00-\u9fff-]', ' ', text)
    text = re.sub(r'\s+', '-', text.strip())
    text = re.sub(r'-+', '-', text)
    text = text.strip('-')
    return text

def build_combined_first_pass():
    """Build combined markdown without link conversion, to get pandoc's actual anchors."""
    combined = "# KVDPU 全流程文档\n\n## 目录\n\n"
    for i, (_, title) in enumerate(NOTES, 1):
        combined += f"{i}. {title}\n"
    combined += "\n\n"

    for note_file, note_title in NOTES:
        filepath = os.path.join(VAULT, note_file)
        with open(filepath, 'r') as f:
            content = f.read()
        content = strip_frontmatter(content)
        content = strip_warnings(content)
        # Remove wikilinks for first pass
        content = re.sub(r'\[\[([^\]|]+?)(\|([^\]]+?))?\]\]', lambda m: m.group(3) or m.group(1), content)
        content = f"# {note_title}\n\n" + content

        # Demote sub-headings
        lines = content.split('\n')
        result = []
        first_h1 = True
        for line in lines:
            m = re.match(r'^(#+) ', line)
            if m:
                level = len(m.group(1))
                if level == 1 and first_h1:
                    first_h1 = False
                    result.append(line)
                else:
                    result.append('#' + line)
            else:
                result.append(line)
        combined += '\n'.join(result) + "\n\n"

    return combined

def get_pandoc_anchors(md_content):
    """Run pandoc to get actual anchor IDs."""
    result = subprocess.run(
        ['pandoc', '-t', 'html', '--columns=200'],
        input=md_content, capture_output=True, text=True
    )
    anchors = re.findall(r'id="([^"]*)"', result.stdout)
    return [a for a in anchors if not a.startswith('cb')]

def convert_wikilinks(content, anchor_set):
    """Convert [[Note#Section]] to [display](#anchor) using real pandoc anchors."""

    def find_best_anchor(section_text):
        """Find the best matching anchor for a section name."""
        slug = pandoc_slugify(section_text)
        if slug in anchor_set:
            return slug

        # Try partial match
        for anchor in anchor_set:
            if slug in anchor or anchor in slug:
                return anchor

        # Try matching key words
        words = [w for w in slug.split('-') if len(w) > 1]
        if words:
            for anchor in anchor_set:
                if all(w in anchor for w in words[:3]):
                    return anchor

        return None

    def replace_wikilink(match):
        full = match.group(1)
        display = match.group(3) if match.group(3) else full

        if '#' in full:
            note_part, section_part = full.split('#', 1)
            anchor = find_best_anchor(section_part)
            if anchor:
                # Shorten display for table cells
                short_display = section_part
                if len(short_display) > 40:
                    short_display = short_display[:37] + "..."
                return f'[{short_display}](#{anchor})'
            else:
                return f'**{section_part}**'
        else:
            # Note-level link
            anchor = find_best_anchor(full)
            if not anchor:
                # Try matching against our note titles
                for _, title in NOTES:
                    clean = re.sub(r'\s*\(AI draft\)', '', full)
                    if clean in title or title in clean or full in title:
                        anchor = find_best_anchor(title)
                        break
            if anchor:
                return f'[{display}](#{anchor})'
            else:
                return f'**{display}**'

    return re.sub(r'\[\[([^\]|]+?)(\|([^\]]+?))?\]\]', replace_wikilink, content)

def main():
    # Step 1: Build first pass to get pandoc anchors
    first_pass = build_combined_first_pass()
    anchors = get_pandoc_anchors(first_pass)
    anchor_set = set(anchors)
    print(f"Found {len(anchor_set)} unique anchors")

    # Step 2: Build final combined markdown with proper links
    combined = ""
    combined += "\\hypertarget{toc}{}\n\n"
    combined += "# KVDPU 全流程文档\n\n"
    combined += "> 本文汇总了 KVDPU 项目的核心笔记。\n\n"
    combined += "## 目录\n\n"

    toc_anchors = [
        ("全流程对比", "全流程对比"),
        ("vLLM 存储侧接口阅读笔记", "vllm-存储侧接口阅读笔记"),
        ("LMCache 存储侧阅读笔记", "lmcache-存储侧阅读笔记"),
        ("KVDPU V1 API Schema", "kvdpu-v1-api-schema"),
        ("KVDPU V1 API 实例", "kvdpu-v1-api-实例"),
        ("KVDPU 基本假设", "kvdpu-基本假设"),
    ]
    for i, (title, anchor) in enumerate(toc_anchors, 1):
        combined += f"{i}. [{title}](#{anchor})\n"
    combined += "\n\\newpage\n\n"

    for note_file, note_title in NOTES:
        filepath = os.path.join(VAULT, note_file)
        with open(filepath, 'r') as f:
            content = f.read()

        content = strip_frontmatter(content)
        content = strip_warnings(content)

        # Convert wikilinks to internal PDF links
        content = convert_wikilinks(content, anchor_set)

        content = f"# {note_title}\n\n" + content

        # Remove duplicate H1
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

        # Demote sub-headings
        lines = content.split('\n')
        result = []
        first_h1 = True
        for line in lines:
            m = re.match(r'^(#+) ', line)
            if m:
                level = len(m.group(1))
                if level == 1 and first_h1:
                    first_h1 = False
                    result.append(line)
                else:
                    result.append('#' + line)
            else:
                result.append(line)
        content = '\n'.join(result)

        content += "\n\n[↑ 回到目录](#toc)\n\n\\newpage\n\n"
        combined += content

    output = os.path.join(VAULT, "Sources/kvdpu_combined_v3.md")
    with open(output, 'w') as f:
        f.write(combined)
    print(f"Written to {output} ({len(combined)} chars)")

if __name__ == '__main__':
    main()
