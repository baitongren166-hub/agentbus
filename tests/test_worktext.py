"""纯文本回放，不执行测试数据中的命令。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import activity
import jobs
import worktext


class WorkTextTest(unittest.TestCase):
    def test_mobile_session(self):
        prefix = "跑命令：'export B=sample; export P=苹果遥控.py; export R=/tmp/x; "
        for text, expected in [
            ('date; python3 -u - <<PY import os; t=tunnel()', '检查手机连接'),
            ('tail -15 first.txt; ps -axo pid,etime,command | grep xcodebuild', '检查手机连接服务进程'),
            ('tail -13 first.txt; python3 -c "read(操作SOP.md)"', '查阅操作说明'),
            ('grep "TEST FAILED" ~/wda/run.log', '查看设备服务日志'),
            ('ffmpeg -i clip.mov -af silencedetect', '检查音频和音量')]:
            self.assertEqual(worktext.describe(prefix + text), expected)
            self.assertEqual(activity.plain("做", "[exec_command] " + text.replace("date;", "export P=苹果遥控.py;")), expected)

    def test_description_and_raw_text(self):
        self.assertEqual(worktext.describe("bash：核对截图尺寸"), "核对截图尺寸")
        self.assertEqual(worktext.describe("修复 iPhone 连接，检查录制开头没有声音的问题"), "修复 iPhone 连接，检查录制开头没有声音的问题")
        self.assertEqual(worktext.describe("python3 -m unittest"), "运行自动化测试")
        for raw in ('{"method":"mock"}', 'mcp__example_tool', 'export TMP=/tmp/out; python service.py',
                    'zsh -lc "npm run build"', 'Traceback (most recent call last):', 'DEBUG sample'):
            self.assertNotEqual(worktext.describe(raw), raw)

    def test_parallel_and_repeated_steps(self):
        rows = []
        def step(ident, cmd):
            jobs._codex(dict(type='item.started',item=dict(type='command_execution',id=ident,command=cmd)),rows,1)
        def done(ident, code=0):
            jobs._codex(dict(type='item.completed',item=dict(type='command_execution',id=ident,exit_code=code,
                        aggregated_output='Connection refused' if code else 'ok')),rows,2)
        step('x','python3 phone.py')
        step('y','git status')
        done('y')
        step('z','git status')
        done('z')
        done('x', 1)
        compact = worktext.compact(rows)
        self.assertEqual([(r["k"],r["count"]) for r in compact],[("结果",2),("错",1)])
        self.assertEqual(compact[0]['text'],'检查工作区改动')
        self.assertIn("连接被拒绝",compact[1]['text'])
        self.assertIn("运行 phone.py",compact[1]['text'])

    def test_redaction(self):
        out = []
        jobs._ev(out,1,"做","export API_KEY=sentinel","Authorization: Bearer sentinel")
        self.assertNotIn('sentinel',str(out))

    def test_per_job_cache_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'job.live'
            rec=dict(out=str(f),kind='codex',run='fake',_file=str(f.with_suffix('.json')))
            for cmd,expected in [('git diff','对比代码改动'),('ffprobe -v quiet clip.mov','检查媒体信息 clip.mov')]:
                f.write_text(json.dumps(dict(type='item.started',item=dict(id="a",type="command_execution",command=cmd)))+'\n')
                self.assertEqual(jobs.brief(rec),expected)
                self.assertEqual(jobs.view(rec)["summary"][0]["text"],expected)
            self.assertFalse(jobs.brief(dict(rec,queued=True)))

    def test_error_not_success(self):
        rows=[]
        jobs._opencode(dict(type="tool_use",part=dict(tool="bash",state=dict(status="error",
                        input=dict(command="python3 script.py"),error="permission denied"))),rows,2)
        self.assertEqual(worktext.compact(rows)[0]["k"],"错")
        self.assertEqual(worktext.compact(rows)[0]["text"],"权限不足")

    def test_command_targets_and_privacy(self):
        cmd = '/bin/zsh -lc "cd /private/tmp; export API_KEY=' + 'x'*300 + '; tail -20 run.log; python3 render.py > frame.log"'
        events = []
        jobs._codex(dict(type='item.started',item=dict(type='command_execution',id='a',command=cmd)),events,1)
        label = worktext.compact(events)[0]['text']
        self.assertEqual(label, '运行 render.py · 查看日志 run.log · 写入 frame.log')
        self.assertNotIn('xxxxxxxx',str(events))
        self.assertEqual(worktext.action('cat "/tmp/第一 版.md" credentials.json private_token.txt'), '查看 第一 版.md')
        self.assertEqual(worktext.action('[exec_command] {"cmd":"tail -f /tmp/video.log"}'), '查看日志 video.log')
        self.assertEqual(worktext.action("rg -n statusDots ui/shared.js"), "搜索 「statusDots」、shared.js")
        self.assertNotIn('secret', worktext.action('rg SECRET_KEY config.json').lower())

    def test_replies_stay_visible_during_long_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)/'job.live'
            reply = '刚运行了 git diff，接下来核对音轨。' + '原话'*140 + ' API_KEY=sentinel'
            items = [dict(type='item.completed',item=dict(type='agent_message',text=reply))]
            for i in range(70):
                items.append(dict(type='item.started',item=dict(type='command_execution',id=str(i),command=f'tail {i}.log')))
            f.write_text(''.join(json.dumps(x)+'\n' for x in items))
            d = jobs.view(dict(kind='codex',out=str(f)))
            self.assertEqual(len(d['summary']),60)
            self.assertTrue(d['latest_reply'].startswith(reply[:290]))
            self.assertNotIn('sentinel',d['latest_reply'])
            self.assertEqual(d['summary'][-1]['text'],'查看日志 69.log')
            f.write_text('DEBUG raw output\n')
            self.assertFalse(jobs.view(dict(kind='codex',out=str(f)))['latest_reply'])

    def test_results_pair_after_tail_cut_and_keep_distinct_counts(self):
        events = []
        for i,n in enumerate((1,2,2)):
            item = dict(type='command_execution', id=str(i), command='pytest test_audio.py',
                        aggregated_output=f'{n} passed, 1 skipped in 3s', exit_code=0)
            jobs._codex(dict(type='item.completed',item=item),events,1)
        summary = worktext.compact(events)
        self.assertEqual([x['count'] for x in summary], [1,2])
        self.assertEqual(summary[0]['text'], '测试 test_audio.py')
        self.assertEqual(summary[1]['outcome'], '2 项通过，1 项跳过')
        self.assertEqual(worktext.outcome('frame=  120 fps=30 time=00:00:04.0'), '已处理 120 帧 · 00:00:04')
        self.assertFalse(worktext.outcome('token=sentinel'))

    def test_activity_targets_and_tool_parameters(self):
        from unittest.mock import patch
        with patch.dict(activity.SOURCES, sample=lambda: [(2,"做","[exec_command] cat /tmp/hud.css")]):
            self.assertEqual(activity.recent("sample")[0]["plain"],"查看 hud.css")
        self.assertEqual(worktext.tool_action("Read", {"filePath":"/tmp/test.js"}), "查看 test.js")
        self.assertEqual(worktext.tool_action("edit_file", {"AbsolutePath":"/tmp/test.js"}), "修改 test.js")
