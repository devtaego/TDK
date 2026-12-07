import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock,patch

import requests

import naver_news_live as naver


class NaverLiveTest(unittest.TestCase):
    def config(self,mode='hub'):
        return dict(NAVER_NEWS_API=mode,NAVER_CLIENT_ID='TEST_CLIENT_ID',NAVER_CLIENT_SECRET='TEST_CLIENT_SECRET')

    def session(self):
        session=MagicMock()
        session.get.return_value.status_code=200
        session.get.return_value.content=b'{"items": [], "total": 0}'
        session.get.return_value.json.return_value={'items':[],'total':0}
        return session

    def test_both_authentication_modes(self):
        for mode,header in [('hub','X-NCP-APIGW-API-KEY'),('developers','X-Naver-Client-Secret')]:
            session=self.session()
            naver.lookup(session,self.config(mode),'한국은행',20)
            args,kwargs=session.get.call_args
            self.assertEqual(args[0],naver.ENDPOINTS[mode])
            self.assertEqual(kwargs['headers'][header],'TEST_CLIENT_SECRET')
            self.assertNotIn('TEST_CLIENT_SECRET',json.dumps(kwargs['params']))
            self.assertFalse(kwargs['allow_redirects'])

    def test_raw_response_is_not_modified(self):
        session=self.session()
        session.get.return_value.content=b'{"items":[],"total":0, "spacing":"original"}'
        result=naver.lookup(session,self.config(),'query',1)
        self.assertEqual(result,session.get.return_value.content)

    def test_missing_credential_error_is_local(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',{},clear=True):
            with self.assertRaisesRegex(RuntimeError,'No API request'):
                naver.configuration(Path(tmp)/'.env')

    def test_unrelated_ecos_key_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env'
            path.write_text('ECOS_API_KEY=DO_NOT_USE\nNAVER_CLIENT_ID=TEST_CLIENT_ID\nNAVER_CLIENT_SECRET=TEST_CLIENT_SECRET\nNAVER_NEWS_API=developers\n')
            self.assertEqual(naver.configuration(path),self.config('developers'))

    def test_error_cannot_expose_credentials(self):
        session=self.session()
        session.get.side_effect=requests.ConnectionError('TEST_CLIENT_SECRET')
        with self.assertRaises(RuntimeError) as error:
            naver.lookup(session,self.config(),'query',1)
        self.assertNotIn('TEST_CLIENT_SECRET',str(error.exception))

    def test_credential_echo_is_discarded(self):
        session=self.session()
        session.get.return_value.content=b'{"items":[],"secret":"TEST_CLIENT_SECRET"}'
        with self.assertRaises(RuntimeError) as error:
            naver.lookup(session,self.config(),'query',1)
        self.assertNotIn('TEST_CLIENT_SECRET',str(error.exception))


if __name__=='__main__':
    unittest.main()
