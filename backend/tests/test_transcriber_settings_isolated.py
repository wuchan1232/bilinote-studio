"""Temporary SQLite + JSON checks; no real credentials, services or uploads."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db.models.providers import Provider
from app.services.transcriber_config_manager import TranscriberConfigManager
from app.services import transcriber_settings as settings


class TranscriberSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = create_engine('sqlite:///:memory:')
        self.addCleanup(self.engine.dispose)
        Provider.__table__.create(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.patch = patch.object(settings, '_session', self.sessions)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.manager = TranscriberConfigManager(str(Path(self.temp.name) / 'transcriber.json'))
        with self.sessions.begin() as db:
            db.add(Provider(id='groq', name='Groq', logo='groq', type='built-in',
                            api_key='private-test-key', base_url='https://audio.invalid/v1', enabled=1))

    def connection(self, **changes):
        return {**settings.groq_connection(), **changes}

    def stored_key(self):
        with self.sessions() as db:
            return db.get(Provider, 'groq').api_key

    @patch.dict(os.environ, BILINOTE_LOCAL_WHISPER='1')
    def test_mask_roundtrip_and_engine_switches_preserve_connection(self):
        self.assertEqual(self.connection()['api_key'], '********')
        settings.save_transcriber_settings(self.manager, transcriber_type='groq',
            groq_model='custom-audio', connection=self.connection())
        for engine in ['bcut', 'kuaishou', 'fast-whisper', 'mlx-whisper', 'groq']:
            settings.save_transcriber_settings(self.manager, transcriber_type=engine)
        self.assertEqual(self.stored_key(), 'private-test-key')
        reloaded = TranscriberConfigManager(str(self.manager.path))
        self.assertEqual(reloaded.get_config()['groq_model'], 'custom-audio')
        self.assertNotIn('private-test-key', self.manager.path.read_text())

    def test_key_change_clear_and_connection_change(self):
        settings.save_transcriber_settings(self.manager, transcriber_type='groq',
            connection=self.connection(api_key='replacement', base_url='https://other.invalid/v1', enabled=False))
        self.assertEqual(self.stored_key(), 'replacement')
        self.assertEqual(self.connection()['base_url'], 'https://other.invalid/v1')
        self.assertFalse(self.connection()['enabled'])
        settings.save_transcriber_settings(self.manager, transcriber_type='groq',
            connection=self.connection(api_key=''))
        self.assertEqual(self.stored_key(), '')
        self.assertEqual(self.connection()['api_key'], '')

    @patch.dict(os.environ, BILINOTE_LOCAL_WHISPER='1')
    def test_local_models_independent_and_legacy_value_preserved(self):
        self.manager._write({'transcriber_type': 'mlx-whisper', 'whisper_model_size': 'medium'})
        self.manager.update_config('fast-whisper', whisper_model_size='tiny')
        self.assertEqual(self.manager.get_whisper_model_size(), 'tiny')
        self.manager.update_config('mlx-whisper')
        self.assertEqual(self.manager.get_whisper_model_size(), 'medium')
        self.manager.update_config('mlx-whisper', mlx_whisper_model_size='large-v3')
        self.manager.update_config('bcut')
        self.manager.update_config('fast-whisper')
        self.assertEqual(self.manager.get_whisper_model_size(), 'tiny')
        self.manager.update_config('mlx-whisper')
        self.assertEqual(self.manager.get_whisper_model_size(), 'large-v3')

    def test_invalid_settings_do_not_change_key_or_file(self):
        self.manager.update_config('bcut')
        original = self.manager.path.read_bytes()
        for connection, extra in [
            (self.connection(base_url='https://'), {}),
            (self.connection(base_url='https://secret@audio.invalid'), {}),
            (self.connection(api_key='wrong***mask'), {}),
            (self.connection(api_key='new-secret'), {'groq_model': ''}),
        ]:
            with self.assertRaises(ValueError):
                settings.save_transcriber_settings(self.manager, transcriber_type='groq', connection=connection, **extra)
            self.assertEqual(self.stored_key(), 'private-test-key')
            self.assertEqual(self.manager.path.read_bytes(), original)
        with self.assertRaises(ValueError):
            settings.save_transcriber_settings(self.manager, transcriber_type='bcut', connection=self.connection())

    def test_database_failure_restores_previous_json(self):
        self.manager.update_config('bcut')
        original = self.manager.path.read_bytes()
        with patch('sqlalchemy.orm.Session.commit', side_effect=RuntimeError('simulated disk failure')):
            with self.assertRaises(RuntimeError):
                settings.save_transcriber_settings(self.manager, transcriber_type='groq',
                    groq_model='changed', connection=self.connection(api_key='changed'))
        self.assertEqual(self.manager.path.read_bytes(), original)
        self.assertEqual(self.stored_key(), 'private-test-key')

    def test_missing_legacy_provider_can_be_configured(self):
        with self.sessions.begin() as db:
            db.delete(db.get(Provider, 'groq'))
        self.assertEqual(self.connection()['api_key'], '')
        settings.save_transcriber_settings(self.manager, transcriber_type='groq',
            connection=self.connection(api_key='first-key'))
        self.assertEqual(self.stored_key(), 'first-key')

    def test_is_model_ready_uses_model_download_state_and_blocks_generate_note(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.routers import config as config_router
        from app.routers import note as note_router
        from app.transcriber import model_download_state as dl_state

        model_root = Path(self.temp.name) / 'models'
        whisper_dir = model_root / 'whisper'
        mlx_dir = model_root / 'mlx-whisper'
        whisper_dir.mkdir(parents=True)
        mlx_dir.mkdir(parents=True)

        def cleanup_keys():
            for key in ('tiny', 'mlx-tiny'):
                dl_state._status.pop(key, None)
                dl_state._errors.pop(key, None)

        self.addCleanup(cleanup_keys)
        cleanup_keys()

        with patch.object(config_router, 'get_model_dir', side_effect=lambda sub='whisper': str(model_root / sub)), \
             patch('app.edition.require_local_transcriber'):
            # fast-whisper 未下载
            self.manager.update_config('fast-whisper', whisper_model_size='tiny')
            res = self.manager.is_model_ready()
            self.assertFalse(res['ready'])
            self.assertFalse(res['downloading'])
            self.assertIn('tiny', res['reason'])

            # fast-whisper 正在下载
            dl_state.mark_downloading('tiny')
            res = self.manager.is_model_ready()
            self.assertFalse(res['ready'])
            self.assertTrue(res['downloading'])
            self.assertIn('正在下载', res['reason'])

            # fast-whisper 下载落盘后就绪
            dl_state.mark_done('tiny')
            tiny_dir = whisper_dir / 'whisper-tiny'
            tiny_dir.mkdir()
            (tiny_dir / 'model.bin').write_bytes(b'ok')
            res = self.manager.is_model_ready()
            self.assertTrue(res['ready'])
            self.assertFalse(res['downloading'])

            # mlx-whisper 未下载与下载中
            (tiny_dir / 'model.bin').unlink()
            self.manager.update_config('mlx-whisper', mlx_whisper_model_size='tiny')
            res = self.manager.is_model_ready()
            self.assertFalse(res['ready'])
            self.assertFalse(res['downloading'])

            dl_state.mark_downloading('mlx-tiny')
            res = self.manager.is_model_ready()
            self.assertFalse(res['ready'])
            self.assertTrue(res['downloading'])

            # mlx-whisper 下载落盘后就绪
            dl_state.mark_done('mlx-tiny')
            with patch.object(config_router, '_check_mlx_whisper_model_exists', return_value=True):
                res = self.manager.is_model_ready()
            self.assertTrue(res['ready'])
            self.assertFalse(res['downloading'])

            # 依赖导入失败时：本地引擎 fail-closed 拦截，在线引擎仍放行
            with patch.dict('sys.modules', {'app.transcriber.model_download_state': None, 'app.routers.config': None}):
                res_local = self.manager.is_model_ready()
                self.assertFalse(res_local['ready'])
                self.assertIn('无法检查本地转写模型状态', res_local['reason'])
                self.manager.update_config('groq')
                res_online = self.manager.is_model_ready()
                self.assertTrue(res_online['ready'])

            # 在线引擎始终就绪
            for online in ('groq', 'bcut'):
                self.manager.update_config(online)
                res = self.manager.is_model_ready()
                self.assertTrue(res['ready'])
                self.assertFalse(res['downloading'])

            # /api/generate_note 提交前拦截返回 300102
            self.manager.update_config('fast-whisper', whisper_model_size='tiny')
            app = FastAPI()
            app.include_router(note_router.router, prefix='/api')
            client = TestClient(app)
            with patch('app.services.transcriber_config_manager.TranscriberConfigManager', return_value=self.manager), \
                 patch.object(note_router.note_storage, 'get_task', return_value=None):
                resp = client.post('/api/generate_note', json={
                    'video_url': 'https://www.bilibili.com/video/BV1test00001',
                    'platform': 'bilibili',
                    'quality': 'fast',
                    'model_name': 'm',
                    'provider_id': 'p',
                })
            body = resp.json()
            self.assertEqual(body['code'], 300102)
            self.assertEqual(body['data']['reason'], 'transcriber_model_not_ready')
            self.assertEqual(body['data']['transcriber_type'], 'fast-whisper')
