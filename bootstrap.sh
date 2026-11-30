#!/bin/bash
set -eu

case $0 in
    */*) cd -- "${0%/*}" ;;
esac

report=setup-report.txt

print_python_report() {
    local candidate output available=0 old_version=
    for candidate in python3 python; do
        command -v "$candidate" >/dev/null 2>&1 || continue
        available=1
        output=$("$candidate" --version 2>&1) || continue
        if [[ $output =~ ^Python[[:space:]](3\.([0-9]+)(\.[0-9]+)?)$ ]]; then
            if (( BASH_REMATCH[2] >= 11 )); then
                printf 'Python\tok\tcore\t%s (%s)\n' "${BASH_REMATCH[1]}" "$candidate"
                return
            fi
            old_version=${BASH_REMATCH[1]}
        fi
    done
    if [[ -n $old_version ]]; then
        printf 'Python\tversion_mismatch\tcore\t%s detected, need 3.11+\n' "$old_version"
    elif (( available )); then
        printf 'Python\tunavailable\tcore\tneed a working Python 3.11+\n'
    else
        printf 'Python\tmissing\tcore\tneed Python 3.11+\n'
    fi
}

report_tool() {
    local group=$1 tool=$2 name=$3 status=missing
    if command -v "$name" >/dev/null 2>&1; then status=on_path; fi
    printf '%s\t%s\t%s\t%s\n' "$tool" "$status" "$group" "$name"
}

{
    printf '%s\n' '# 禅道接入 · 环境初始化报告'
    case $OSTYPE in
        darwin*) printf '%s\n' '平台: macOS' ;;
        linux*) printf '%s\n' '平台: Linux' ;;
        *) printf '%s\n' '平台: 其他 Unix' ;;
    esac
    printf '%s\n' '报告只包含当前终端的工具检查。missing 表示当前命令不可见，可能需要刷新 PATH。'
    printf '%s\n\n' 'ok / on_path 表示基础检测通过。账号登录和实际项目能力由 AI 继续验证。'
    printf '工具\t状态\t适用范围\t说明\n'
    print_python_report
    {
        IFS= read -r header
        while IFS=$'\t' read -r group tool name; do
            report_tool "$group" "$tool" "${name%$'\r'}"
        done
    } < bootstrap-tools.tsv
    case $OSTYPE in
        darwin*) report_tool installer Homebrew brew ;;
        linux*) report_tool installer APT apt-get ;;
    esac
    printf '\n%s\n' \
        '1. 先按 docs/初始化指引.md 补齐 core 项，按研发路线选择 frontend、backend 或 release 工具。' \
        '2. 安装后打开新终端，重新运行初始化，再把 setup-report.txt 发给协助人。' \
        '3. 在本机 AI 打开解压目录，让它读取 setup-report.txt 和 AI接入指令.md，完成环境和登录验证。'
} > "$report"

while IFS= read -r line; do printf '%s\n' "$line"; done < "$report"
printf '\n报告已生成 %s/%s\n' "$PWD" "$report"
