"""Unit tests for micropub.py."""
from unittest.mock import patch

from oauth_dropins import indieauth
from requests import HTTPError
from webutil import testutil, util
from webutil.appengine_config import ndb_client
from webutil.testutil import requests_response

from .. import micropub
from ..micropub import Micropub
from ..source import CreationResult

ENDPOINT = 'http://mp.example/micropub'
MEDIA_ENDPOINT = 'http://mp.example/media'
TOKEN = 'towkin'

PRIVATE_NOTE = {
  'objectType': 'note',
  'content': 'foo bar',
  'to': [{'objectType': 'group', 'alias': '@private'}],
}


class MicropubTest(testutil.TestCase):

  def setUp(self):
    super().setUp()
    Micropub.config.cache.clear()
    self.micropub = Micropub(ENDPOINT, TOKEN)
    self.mock_get = self.start_patch(util.session, 'get')
    self.mock_post = self.start_patch(util.session, 'post')

  def assert_post(self, url=ENDPOINT, **kwargs):
    self.mock_post.assert_called_once()
    args, call_kwargs = self.mock_post.call_args
    self.assertEqual((url,), args)
    self.assertEqual(f'Bearer {TOKEN}', call_kwargs['headers']['Authorization'])
    for key, val in kwargs.items():
      self.assert_equals(val, call_kwargs[key])

  @patch.object(util, 'requests_get')
  def test_from_auth_header(self, mock_get):
    mock_get.return_value = requests_response(
      '', url='http://me/', headers={'Link': f'<{ENDPOINT}>; rel="micropub"'})
    with ndb_client.context():
      auth_entity = indieauth.IndieAuth(id='http://me/', user_json='{}',
                                        access_token_str=TOKEN)

    mp = Micropub.from_auth(auth_entity)
    self.assertEqual(ENDPOINT, mp.endpoint)
    self.assertEqual(TOKEN, mp.access_token)

  @patch.object(util, 'requests_get')
  def test_from_auth_html(self, mock_get):
    mock_get.return_value = requests_response(
      f'<link rel="micropub" href="{ENDPOINT}">', url='http://me/')
    with ndb_client.context():
      auth_entity = indieauth.IndieAuth(id='http://me/', user_json='{}',
                                        access_token_str=TOKEN)

    mp = Micropub.from_auth(auth_entity)
    self.assertEqual(ENDPOINT, mp.endpoint)
    self.assertEqual(TOKEN, mp.access_token)

  @patch.object(util, 'requests_get')
  def test_from_auth_no_endpoint(self, mock_get):
    mock_get.return_value = requests_response('', url='http://me/')
    with ndb_client.context():
      auth_entity = indieauth.IndieAuth(id='http://me/', user_json='{}',
                                        access_token_str=TOKEN)

    with self.assertRaises(AssertionError):
      Micropub.from_auth(auth_entity)

  def test_create_note(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})
    result = self.micropub.create({
      'objectType': 'note',
      'content': 'foo bar',
    })

    self.assert_equals({'id': 'http://my/post', 'url': 'http://my/post'},
                       result.content, result)
    self.assertIsNone(result.error_plain)
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'content': ['foo bar']},
    })

  def test_create_reply(self):
    for kwargs in {}, {'validate': False}:
      with self.subTest(kwargs=kwargs):
        self.mock_post.reset_mock()
        self.mock_post.return_value = requests_response(
          '', headers={'Location': 'http://my/reply'})
        result = self.micropub.create({
          'objectType': 'comment',
          'content': '@hey great post',
          'inReplyTo': [{'url': 'http://reply/target'}],
        }, **kwargs)

        self.assert_equals({'id': 'http://my/reply', 'url': 'http://my/reply'},
                           result.content, result)
        self.assert_post(json={
          'type': ['h-entry'],
          'properties': {
            'content': ['@hey great post'],
            'in-reply-to': ['http://reply/target'],
          },
        })

  def test_create_like(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/like'})
    result = self.micropub.create({
      'objectType': 'activity',
      'verb': 'like',
      'object': {'url': 'http://liked/post'},
    })

    self.assert_equals({'id': 'http://my/like', 'url': 'http://my/like'},
                       result.content, result)
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'like-of': ['http://liked/post']},
    })

  def test_create_repost(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/repost'})
    result = self.micropub.create({
      'objectType': 'activity',
      'verb': 'share',
      'object': {'url': 'http://reposted/post'},
    })

    self.assert_equals({'id': 'http://my/repost', 'url': 'http://my/repost'},
                       result.content, result)
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'repost-of': ['http://reposted/post']},
    })

  def test_create_follow(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/follow'})
    result = self.micropub.create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': 'http://followee/',
    })

    self.assert_equals({'id': 'http://my/follow', 'url': 'http://my/follow'},
                       result.content, result)
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'follow-of': ['http://followee/']},
    })

  def test_create_block_not_implemented(self):
    with self.assertRaises(NotImplementedError):
      self.micropub.create({
        'objectType': 'activity',
        'verb': 'block',
        'object': 'http://blockee/',
      })

    self.mock_post.assert_not_called()

  def test_create_rsvp(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/rsvp'})
    result = self.micropub.create({
      'objectType': 'activity',
      'verb': 'rsvp-yes',
      'object': 'http://event/1',
    })

    self.assert_equals({'id': 'http://my/rsvp', 'url': 'http://my/rsvp'},
                       result.content, result)
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {
        'rsvp': ['yes'],
        'in-reply-to': ['http://event/1'],
      },
    })

  def test_create_with_photo(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})
    self.micropub.create({
      'objectType': 'note',
      'content': 'foo bar',
      'image': [{'url': 'http://a/photo'}],
    })

    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {
        'content': ['foo bar'],
        'photo': ['http://a/photo'],
      },
    })

  def test_create_quote(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})
    self.micropub.create({
      'objectType': 'note',
      'content': 'foo bar',
      'attachments': [
        {'objectType': 'note', 'id': 'http://quoted/post'},
        {'objectType': 'note', 'url': 'http://quoted/other'},
      ],
    })

    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {
        'content': ['foo bar'],
        'quotation-of': ['http://quoted/post', 'http://quoted/other'],
      },
    })

  def test_create_include_link(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})

    self.micropub.create({
      'objectType': 'note',
      'content': 'foo bar',
      'url': 'http://my/post',
    }, include_link=micropub.source.INCLUDE_LINK)

    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'content': ['foo bar\nhttp://my/post']},
    })

  def test_create_strips_server_owned_properties(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})
    obj = {
      'objectType': 'note',
      'id': 'http://existing/post',
      'url': 'http://existing/post',
      'author': {'objectType': 'person', 'url': 'http://me/'},
      'content': 'foo bar',
    }
    self.micropub.create(obj)

    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'content': ['foo bar']},
    })

  def test_create_no_location_header(self):
    self.mock_post.return_value = requests_response('', status=202)
    result = self.micropub.create({
      'objectType': 'note',
      'content': 'foo bar',
    })

    self.assert_equals({}, result.content, result)
    self.assertIsNone(result.error_plain)

  def test_create_error(self):
    self.mock_post.return_value = requests_response(
      {'error': 'invalid_request', 'error_description': 'nope'}, status=400)

    with self.assertRaises(HTTPError):
      self.micropub.create({
        'objectType': 'note',
        'content': 'foo bar',
      })

  def test_create_private(self):
    self.mock_get.return_value = requests_response({
      'visibility': ['public', 'unlisted', 'private'],
    })
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})

    result = self.micropub.create(PRIVATE_NOTE)
    self.assert_equals({'id': 'http://my/post', 'url': 'http://my/post'},
                       result.content, result)

    self.mock_get.assert_called_once()
    args, kwargs = self.mock_get.call_args
    self.assertEqual((ENDPOINT,), args)
    self.assertEqual({'q': 'config'}, kwargs['params'])
    self.assertEqual(f'Bearer {TOKEN}', kwargs['headers']['Authorization'])

    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {
        'content': ['foo bar'],
        'visibility': ['private'],
      },
    })

  def test_create_private_not_supported(self):
    for config in {}, {'visibility': None}, {'visibility': ['public', 'unlisted']}:
      with self.subTest(config=config):
        Micropub.config.cache.clear()
        self.mock_get.return_value = requests_response(config)
        with self.assertRaises(NotImplementedError):
          self.micropub.create(PRIVATE_NOTE)

    self.mock_post.assert_not_called()

  def test_create_private_config_error(self):
    self.mock_get.return_value = requests_response('', status=500)
    with self.assertRaises(HTTPError):
      self.micropub.create(PRIVATE_NOTE)

    self.mock_post.assert_not_called()

  def test_create_other_non_public_audience_not_implemented(self):
    for to in ({'objectType': 'group', 'alias': '@followers'},
               {'objectType': 'person', 'id': 'http://bob.example/'}):
      with self.subTest(to=to), self.assertRaises(NotImplementedError):
        self.micropub.create({**PRIVATE_NOTE, 'to': [to]})

    self.mock_get.assert_not_called()
    self.mock_post.assert_not_called()

  def test_create_public_audience(self):
    self.mock_post.return_value = requests_response(
      '', headers={'Location': 'http://my/post'})
    self.micropub.create({
      **PRIVATE_NOTE,
      'to': [{'objectType': 'group', 'alias': '@public'}],
    })

    self.mock_get.assert_not_called()
    self.assert_post(json={
      'type': ['h-entry'],
      'properties': {'content': ['foo bar']},
    })

  def test_config_cached_per_endpoint_and_token(self):
    self.mock_get.side_effect = [
      requests_response({'visibility': ['private']}),
      requests_response({'visibility': ['public']}),
      requests_response({}),
    ]

    for _ in range(2):
      self.assertEqual({'visibility': ['private']},
                       Micropub(ENDPOINT, TOKEN).config())
      self.assertEqual({'visibility': ['public']},
                       Micropub(ENDPOINT, 'other').config())
      self.assertEqual({}, Micropub('http://other.example/mp', TOKEN).config())

    self.assertEqual(3, self.mock_get.call_count)

  def test_config_not_supported(self):
    for resp in (
        requests_response({'error': 'invalid_request'}, status=400),
        requests_response('', status=404),
        requests_response('', status=405),
        requests_response('', status=501),
        requests_response(''),
        requests_response('<html>hi</html>'),
        requests_response('[]'),
        requests_response('null'),
    ):
      with self.subTest(status=resp.status_code, text=resp.text):
        Micropub.config.cache.clear()
        self.mock_get.reset_mock()
        self.mock_get.return_value = resp
        self.assertEqual({}, self.micropub.config())
        self.assertEqual({}, self.micropub.config())
        self.mock_get.assert_called_once()

  def test_config_auth_error(self):
    for status in 401, 403:
      with self.subTest(status=status):
        self.mock_get.return_value = requests_response('', status=status)
        with self.assertRaises(HTTPError):
          self.micropub.config()

  def test_config_error_not_cached(self):
    self.mock_get.side_effect = [
      requests_response('', status=500),
      requests_response({'visibility': ['private']}),
    ]

    with self.assertRaises(HTTPError):
      self.micropub.config()

    self.assertEqual({'visibility': ['private']}, self.micropub.config())

  def test_update_note(self):
    self.mock_post.return_value = requests_response('', status=204)
    result = self.micropub.update({
      'objectType': 'note',
      'id': 'http://my/post',
      'url': 'http://my/post',
      'author': {'objectType': 'person', 'url': 'http://me/'},
      'content': 'new text',
      'image': [{'url': 'http://a/photo'}],
    })

    self.assert_equals({'id': 'http://my/post', 'url': 'http://my/post'},
                       result.content, result)
    self.assertIsNone(result.error_plain)
    self.assert_post(json={
      'action': 'update',
      'url': 'http://my/post',
      'replace': {
        'content': ['new text'],
        'photo': ['http://a/photo'],
      },
      'delete': ['video', 'audio'],
    })

  def test_update_no_media(self):
    self.mock_post.return_value = requests_response('', status=204)
    self.micropub.update({
      'objectType': 'note',
      'id': 'http://my/post',
      'content': 'new text',
    })

    self.assert_post(json={
      'action': 'update',
      'url': 'http://my/post',
      'replace': {'content': ['new text']},
      'delete': ['photo', 'video', 'audio'],
    })

  def test_update_quote(self):
    self.mock_post.return_value = requests_response('', status=204)
    self.micropub.update({
      'objectType': 'note',
      'id': 'http://my/post',
      'content': 'new text',
      'attachments': [{'objectType': 'note', 'id': 'http://quoted/post'}],
    })

    self.assert_post(json={
      'action': 'update',
      'url': 'http://my/post',
      'replace': {
        'content': ['new text'],
        'quotation-of': ['http://quoted/post'],
      },
      'delete': ['photo', 'video', 'audio'],
    })

  def test_update_url_changed(self):
    self.mock_post.return_value = requests_response(
      '', status=201, headers={'Location': 'http://my/new-post'})
    result = self.micropub.update({
      'objectType': 'note',
      'id': 'http://my/post',
      'content': 'new text',
    })

    self.assert_equals({'id': 'http://my/new-post', 'url': 'http://my/new-post'},
                       result.content, result)

  def test_update_no_id(self):
    result = self.micropub.update({
      'objectType': 'note',
      'content': 'new text',
    })

    self.assertTrue(result.abort)
    self.assertIsNone(result.content)
    self.mock_post.assert_not_called()

  def test_update_block_not_implemented(self):
    with self.assertRaises(NotImplementedError):
      self.micropub.update({
        'objectType': 'activity',
        'verb': 'block',
        'id': 'http://my/block',
        'object': 'http://blockee/',
      })

    self.mock_post.assert_not_called()

  def test_update_error(self):
    self.mock_post.return_value = requests_response(
      {'error': 'insufficient_scope'}, status=403)

    with self.assertRaises(HTTPError):
      self.micropub.update({
        'objectType': 'note',
        'id': 'http://my/post',
        'content': 'new text',
      })

  def test_delete(self):
    self.mock_post.return_value = requests_response('')
    result = self.micropub.delete('http://my/post')

    self.assert_equals({'url': 'http://my/post'}, result.content, result)
    self.assertIsNone(result.error_plain)
    self.assert_post(json={'action': 'delete', 'url': 'http://my/post'})

  def test_delete_error(self):
    self.mock_post.return_value = requests_response(
      {'error': 'not_found'}, status=404)
    with self.assertRaises(HTTPError):
      self.micropub.delete('http://my/post')

  def test_upload_file(self):
    self.mock_get.return_value = requests_response({'media-endpoint': MEDIA_ENDPOINT})
    self.mock_post.return_value = requests_response(
      '', status=201, headers={'Location': 'http://my/photo.jpg'})

    self.assertEqual({'id': 'http://my/photo.jpg', 'url': 'http://my/photo.jpg'},
                     self.micropub.upload_file(b'pic data', 'image/jpeg', alt='a pic'))
    self.assertEqual(MEDIA_ENDPOINT, self.micropub.media_endpoint)

    self.mock_get.assert_called_once()
    args, kwargs = self.mock_get.call_args
    self.assertEqual((ENDPOINT,), args)
    self.assertEqual({'q': 'config'}, kwargs['params'])
    self.assertEqual(f'Bearer {TOKEN}', kwargs['headers']['Authorization'])

    self.assert_post(url=MEDIA_ENDPOINT, files={
      'file': ('file.jpg', b'pic data', 'image/jpeg'),
    })

  def test_upload_file_endpoint_in_constructor(self):
    self.micropub = Micropub(ENDPOINT, TOKEN, media_endpoint=MEDIA_ENDPOINT)
    self.mock_post.return_value = requests_response(
      '', status=201, headers={'Location': 'http://my/video.mp4'})

    self.assertEqual({'id': 'http://my/video.mp4', 'url': 'http://my/video.mp4'},
                     self.micropub.upload_file(b'vid data', 'video/mp4'))
    self.mock_get.assert_not_called()
    self.assert_post(url=MEDIA_ENDPOINT, files={
      'file': ('file.mp4', b'vid data', 'video/mp4'),
    })

  def test_upload_file_no_media_endpoint(self):
    self.mock_get.return_value = requests_response({'syndicate-to': []})

    with self.assertRaises(NotImplementedError):
      self.micropub.upload_file(b'pic data', 'image/jpeg')

    self.mock_post.assert_not_called()

  def test_upload_file_no_location(self):
    self.micropub = Micropub(ENDPOINT, TOKEN, media_endpoint=MEDIA_ENDPOINT)
    self.mock_post.return_value = requests_response('', status=201)

    with self.assertRaises(ValueError):
      self.micropub.upload_file(b'pic data', 'image/jpeg')

  def test_upload_file_error(self):
    self.micropub = Micropub(ENDPOINT, TOKEN, media_endpoint=MEDIA_ENDPOINT)
    self.mock_post.return_value = requests_response(
      {'error': 'invalid_request'}, status=413)

    with self.assertRaises(HTTPError):
      self.micropub.upload_file(b'pic data', 'image/jpeg')
