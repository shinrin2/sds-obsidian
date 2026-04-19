-- Pandoc Lua filter: add vertical borders to all tables
-- V5: Always use p{} columns (wrapping), smart width allocation
function Table(el)
  local colspecs = el.colspecs
  local ncols = #colspecs

  -- Check if pandoc provided any widths
  local has_pandoc_widths = false
  for _, spec in ipairs(colspecs) do
    if spec[2] and spec[2] > 0 then has_pandoc_widths = true end
  end

  local col_letters = {}
  local total = 0.96  -- fraction of linewidth to use

  if has_pandoc_widths then
    -- Use pandoc's proportional widths, scaled to total
    local sum = 0
    for _, spec in ipairs(colspecs) do
      sum = sum + (spec[2] or (1.0 / ncols))
    end
    for i, spec in ipairs(colspecs) do
      local w = spec[2] or (1.0 / ncols)
      local scaled = (w / sum) * total
      col_letters[i] = "p{" .. string.format("%.4f", scaled) .. "\\linewidth}"
    end
  else
    -- No widths from pandoc: distribute equally
    local each = total / ncols
    for i = 1, ncols do
      col_letters[i] = "p{" .. string.format("%.4f", each) .. "\\linewidth}"
    end
  end

  local colspec_str = "|" .. table.concat(col_letters, "|") .. "|"

  local blocks = {}
  table.insert(blocks, pandoc.RawBlock("latex",
    "\\begingroup\\footnotesize\\setlength{\\tabcolsep}{4pt}\n" ..
    "\\begin{longtable}{" .. colspec_str .. "}"))

  -- Header row
  table.insert(blocks, pandoc.RawBlock("latex", "\\hline"))
  for _, row in ipairs(el.head.rows) do
    local cells = {}
    for _, cell in ipairs(row.cells) do
      local content = pandoc.utils.stringify(cell.contents)
      table.insert(cells, "\\textbf{" .. content .. "}")
    end
    table.insert(blocks, pandoc.RawBlock("latex",
      table.concat(cells, " & ") .. " \\\\ \\hline"))
  end

  -- Body rows
  for _, body in ipairs(el.bodies) do
    for _, row in ipairs(body.body) do
      local cells = {}
      for _, cell in ipairs(row.cells) do
        local doc = pandoc.Pandoc(cell.contents)
        local rendered = pandoc.write(doc, "latex")
        rendered = rendered:gsub("\\begin{document}\n?", "")
        rendered = rendered:gsub("\\end{document}\n?", "")
        rendered = rendered:gsub("\n$", "")
        rendered = rendered:gsub("\n\n", " \\newline ")
        rendered = rendered:gsub("\n", " ")
        table.insert(cells, rendered)
      end
      table.insert(blocks, pandoc.RawBlock("latex",
        table.concat(cells, " & ") .. " \\\\ \\hline"))
    end
  end

  table.insert(blocks, pandoc.RawBlock("latex",
    "\\end{longtable}\n\\endgroup"))

  return blocks
end
