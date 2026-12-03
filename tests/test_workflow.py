import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import worker
import frames
from validation import check_math


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = self.root/'materials'
        self.library = self.root/'library'
        for mock in (patch.object(worker, 'CACHE', self.cache),
                     patch.object(worker, 'library', return_value=self.library)):
            mock.start()
            self.addCleanup(mock.stop)
        self.sub = self.root/'Lecture 2.srt'
        self.sub.write_text('1\n00:00:00,000 --> 00:00:05,000\nFirst example\n\n'
                            '2\n00:00:07,000 --> 00:00:12,000\nSecond example\n', 'utf8')
        self.args = {'subtitle':str(self.sub)}

    def material(self):
        result = worker.prepare(self.args)
        folder = self.cache/result['job']
        return folder, worker.read_json(folder/'material.json')

    def note(self, formula='$1+1=2$'):
        return '# 课程\n\n## 知识点\n'+formula+'\n\n[0:00](#t-0)\n\n## 自测\n求和\n\n## 答案\n2'

    def test_completed_material_reused_without_reading_subtitles(self):
        first = worker.prepare(self.args)
        with patch.object(worker, 'cues', side_effect=AssertionError('read again')):
            second = worker.prepare(self.args)
        self.assertEqual(first['job'], second['job'])
        self.assertTrue(second['cached'])

    def test_refresh_creates_new_job_and_preserves_old_material(self):
        first = worker.prepare(self.args)
        second = worker.prepare({**self.args, 'refresh':True})
        self.assertNotEqual(first['job'], second['job'])
        self.assertTrue((self.cache/first['job']/'material.json').exists())

    def test_changed_subtitle_invalidates_material(self):
        first = worker.prepare(self.args)
        self.sub.write_text(self.sub.read_text('utf8').replace('First', 'Corrected first'), 'utf8')
        second = worker.prepare(self.args)
        self.assertNotEqual(first['job'], second['job'])

    def test_deleted_cache_recovers(self):
        first = worker.prepare(self.args)
        (self.cache/first['job']/'material.json').unlink()
        second = worker.prepare(self.args)
        self.assertFalse(second['cached'])

    def test_failed_refresh_does_not_replace_usable_cache(self):
        first = worker.prepare(self.args)
        with patch.object(worker, 'cues', side_effect=RuntimeError('failed')):
            with self.assertRaises(RuntimeError):
                worker.prepare({**self.args, 'refresh':True})
        self.assertEqual(first['job'], worker.prepare(self.args)['job'])

    def test_asr_prompt_is_not_cached_as_success(self):
        remote = {'url':'https://www.youtube.com/watch?v=abcdefghijk'}
        info = {'title':'Lesson','duration':12}
        with patch.object(worker,'resolve',return_value=(info,'yt-abcdefghijk',remote['url'])), \
             patch.object(worker,'platform_subs',return_value=([],'')), \
             patch.object(worker,'download',return_value=self.root/'audio.wav'), \
             patch.object(worker,'transcribe',return_value=([[0,12,'Text']],'ASR')) as asr:
            self.assertTrue(worker.prepare(remote)['needs_asr'])
            result = worker.prepare({**remote,'asr':True})
            self.assertIn('job', result)
            self.assertEqual(1, asr.call_count)

    def test_katex_rejects_balanced_dollars_with_invalid_tex(self):
        self.assertTrue(check_math(r'$\frac{1}{$'))
        self.assertTrue(check_math(r'$$\begin{matrix}1&2\end{bmatrix}$$'))

    def test_supported_formulas_and_code_samples(self):
        md = r'$\frac{1}{2}$'+'\n'+r'\[\begin{bmatrix}1&2\\3&4\end{bmatrix}\]'
        md += '\n```python\nprice = "$broken"\n```\n`$also broken`\n'
        self.assertEqual([], check_math(md))

    def test_escaped_dollars_and_unmatched_delimiters(self):
        self.assertEqual([], check_math(r'价格 \$5，$x+1$'))
        self.assertTrue(check_math('$a$$b$'))
        self.assertTrue(check_math(r'\[x+1'))

    def test_nested_math_in_text_and_tags(self):
        self.assertEqual([], check_math(r'$$\text{$S$ 与 $T$ 正交}$$'))
        self.assertEqual([], check_math(r'$C\cdot(\text{$D$ 的第二列})$'))
        self.assertEqual([], check_math(r'$$x<1\tag{$\ast$}$$'))
        self.assertEqual([], check_math(r'$\{x\}$'))

    def test_renderer_failure_blocks_save(self):
        folder, meta = self.material()
        with patch('validation.subprocess.run', side_effect=OSError('missing')):
            result = worker.archive(folder, meta, {'markdown':self.note()})
        self.assertFalse(result['saved'])
        self.assertFalse(self.library.exists())

    def test_wrong_math_never_reported_as_verified(self):
        folder, meta = self.material()
        result = worker.review(folder, meta, self.note('$1+1=3$'))
        self.assertTrue(result['format_passed'])
        self.assertFalse(result['content_verified'])
        self.assertTrue(result['warnings'])

    def test_invalid_source_link_and_image_block_save(self):
        folder, meta = self.material()
        for extra in ('\n![missing](images/000001-aaaaaaaaaaaa.jpg)', '\n[bad](#t-9999)'):
            self.assertFalse(worker.archive(folder,meta,{'markdown':self.note()+extra})['saved'])

    def test_edited_original_and_new_versions_are_all_discoverable(self):
        folder, meta = self.material()
        first = worker.archive(folder,meta,{'markdown':self.note(),'topic':'课程A'})
        original = Path(first['note'])
        original.write_text(original.read_text('utf8')+'\n我的批注', 'utf8')
        second = worker.archive(folder,meta,{'markdown':self.note('$2+2=4$'),'topic':'课程B'})
        self.assertIn('我的批注', original.read_text('utf8'))
        self.assertTrue(second['protected_edits'])
        index = unquote(Path(second['index']).read_text('utf8'))
        self.assertIn(Path(second['note']).name, index)
        self.assertIn('## 课程B', index)
        self.assertNotIn('## 课程A', index)
        history = unquote(Path(second['versions']).read_text('utf8'))
        self.assertIn('讲义.md', history)
        self.assertIn(Path(second['note']).name, history)
        revised = Path(second['note'])
        revised.write_text(revised.read_text('utf8')+'\n新版批注', 'utf8')
        third = worker.archive(folder,meta,{'markdown':self.note('$3+3=6$')})
        self.assertIn('新版批注', revised.read_text('utf8'))
        history = unquote(Path(third['versions']).read_text('utf8'))
        for item in (original,revised,Path(third['note'])):
            self.assertIn(item.name, history)

    def test_old_database_migrates_and_natural_course_order(self):
        folder,meta = self.material()
        first = worker.archive(folder,meta,{'markdown':self.note()})
        db = self.library/'.lectures.json'
        records = json.loads(db.read_text('utf8'))
        for key in ('latest','versions','updated'):
            records[meta['key']].pop(key)
        db.write_text(json.dumps(records), 'utf8')
        worker.archive(folder,meta,{'markdown':self.note('$2+2=4$')})
        other = {**meta,'key':'local-other','title':'Lecture 10'}
        worker.archive(folder,other,{'markdown':self.note()})
        index = Path(first['index']).read_text('utf8')
        self.assertLess(index.index('Lecture 2'),index.index('Lecture 10'))

    def test_read_pagination_preserves_cues(self):
        _,meta = self.material()
        first = worker.read(meta,{'limit':1})
        second = worker.read(meta,{'cursor':first['next'],'limit':1})
        self.assertEqual(2, len(first['cues']+second['cues']))
        self.assertIsNone(second['next'])
        self.assertEqual(2, second['read_until'])

    def test_evidence_returns_actual_source_not_validation_claim(self):
        _,meta = self.material()
        result = worker.evidence(meta,'7')
        self.assertIn('Second example',str(result['evidence']))
        self.assertFalse(result['content_verified'])
        for seconds in ('-1','999','nan',','.join(['1']*9)):
            with self.assertRaises(ValueError):worker.evidence(meta,seconds)

    def test_repeated_frame_uses_image_and_ocr_without_ffmpeg(self):
        folder,meta = self.material()
        meta['media'] = str(self.root/'video.mp4')
        images = folder/'images';images.mkdir()
        (images/'000001-aaaaaaaaaaaa.jpg').write_bytes(b'cached image')
        (images/'000001-aaaaaaaaaaaa.json').write_text('["cached OCR"]','utf8')
        with patch.object(frames,'binary',side_effect=AssertionError('decoded again')):
            result = frames.extract(folder,meta,{'seconds':'1'})
        self.assertTrue(result['frames'][0]['cached'])
        self.assertEqual(['cached OCR'],result['frames'][0]['ocr'])


if __name__ == '__main__':
    unittest.main()
