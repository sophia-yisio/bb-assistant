"""Plain Markdown from the same structured result used by the CLI."""
import json
import re


def literal(value):
    """Render evidence as code without allowing headings, links or table cells."""
    s = " ".join(str(value).split()).replace("|","¦")
    if not s:
        return "—"
    delim = chr(96) * (1 + max([len(t) for t in re.findall(chr(96)+"+",s)] or [0]))
    return delim+" "+s+" "+delim


def citation(ref):
    if not ref:
        return ""
    version = ref.get("teacher_version")
    label = f"{version['item']} v{version['revision']} · " if version else ""
    return label + f"{ref['source_id']} L{ref['line']}  {ref['quote']}"


def format_report(result):
    summary = result["summary"]
    names = {"pass":"已核对的必交项通过", "fail":"有必交项未满足",
             "unknown":"仍有必交项待确认", "na":"没有适用的必交项"}
    sections = ["必须处理","需要确认","建议与加分项","已通过","不适用或已撤销"]
    groups = {section:[] for section in sections}
    changes = {"modified":"修改","baseline":"首次核对","added":"新增","omitted":"本次未提及",
               "withdrawn":"明确撤销","conflict":"来源冲突","unchanged":"未变"}
    lines = ["# Blackboard Assistant · 交付复查", "",
             f"**{names[summary['verdict']]}**", "",
             "项目 "+ literal(result["course"])+" / "+literal(result["assignment"]),
             "", "核验对象 "+literal(result["target"])+" · SHA-256 "+literal(result["target_sha256"] or "无法读取"),
             "", "适用范围 "+literal(json.dumps(summary["scope"],ensure_ascii=False,sort_keys=True)),
             "", "历史状态 "+literal(result["history_status"])]
    if result.get("events"):
        lines += ["", "## 时间记录", "", "仅核对文件。提交时间和生效范围仍需按实际记录确认。"]
        names = {"published":"发布", "effective":"生效", "deadline":"截止", "late_until":"迟交截止"}
        for event in result["events"]:
            time = event["utc"] if event["status"] == "observed" else event["status"]
            lines.append("- " + names[event["kind"]] + " " + literal(time) + " · " +
                         literal(citation(event["evidence"])))
    if result.get("unresolved"):
        lines += ["", "## 尚未解析的条款", ""]
        lines.extend("- " + literal(citation(ref)) for ref in result["unresolved"])
    for item in result["rules"]:
        status = item["status"]
        bucket = (4 if status=="N/A" else 2 if item["strength"]!="required" else
                  {"FAIL":0,"UNKNOWN":1,"PASS":3}[status])
        groups[sections[bucket]].append(item)
    for section,items in groups.items():
        if not items:
            continue
        lines += ["",f"## {section}（{len(items)}）"]
        for item in items:
            current = item.get("evidence")
            previous = item.get("previous_evidence")
            title = literal(item["rule_id"])+" · "+literal(item.get("path",""))
            lines += ["",f"### {title}", "",f"- {changes[item['change']]} · {item['status']}"]
            if previous and (not current or item["change"] in ("modified","withdrawn","conflict")):
                lines.append("- 原依据 "+literal(citation(previous)))
            if current:
                lines.append("- 依据 "+literal(citation(current)))
            if item.get("conflict"):
                lines.append("- 冲突依据 "+literal(citation(item["conflict"])))
            if item.get("previous_status"):
                lines.append("- 同一份文件按旧要求核验 "+literal(item["previous_status"]))
            for key,label in (("missing_scope","缺少范围"),("missing_entry","包内未找到"),
                              ("other_locations","其他路径"),("matched","已匹配"),
                              ("observed","检查记录"),("reason","说明")):
                if item.get(key):
                    value = item[key]
                    if not isinstance(value,str):
                        value = json.dumps(value,ensure_ascii=False,sort_keys=True)
                    lines.append("- "+label+" "+literal(value))
            if item.get("in_workdir"):
                lines.append("- 下一步　工作目录中已有该文件，按要求的路径重新打包，再复查新 ZIP。")
            elif item.get("action") and status!="N/A":
                lines.append("- 下一步　"+literal(item["action"]))
    lines += ["","仅覆盖所列规则。文件存在、标题匹配或保存过输出均不能证明内容正确。未执行代码或代为提交。"]
    return "\n".join(lines)+"\n"
