"""Unit tests for as1.py."""
import copy
import re
from unittest.mock import patch

from webutil import testutil, util
from webutil.testutil import head_returns_200, requests_response

from .. import as1

ACTOR = {
  'objectType': 'person',
  'id': 'tag:fake.com:444',
  'displayName': 'Bob',
  'url': 'https://plus.google.com/bob',
  'image': {'url': 'https://bob/picture'},
}
NOTE = {
  'objectType': 'note',
  'id': 'tag:fake.com:my-note',
  'url': 'http://fake.com/my-note',
  'content': 'my note',
  'published': '2012-02-22T20:26:41',
}
MENTION = copy.deepcopy(NOTE)
MENTION['tags'] = [{
  'objectType': 'mention',
  'url': 'https://alice',
  'displayName': 'Alice',
}]
LIKES = [{
  'verb': 'like',
  'author': {'id': 'tag:fake.com:person', 'numeric_id': '5'},
  'object': {'url': 'http://foo/like/5'},
}, {
  'verb': 'like',
  'author': {'id': 'tag:fake.com:6'},
  'object': {'url': 'http://bar/like/6'},
}]
REACTIONS = [{
  'id': 'tag:fake.com:apple',
  'verb': 'react',
  'content': '✁',
  'author': {'id': 'tag:fake.com:5'},
  'object': {'url': 'http://foo/like/5'},
}]
SHARES = [{
  'verb': 'share',
  'author': {'id': 'tag:fake.com:3'},
  'object': {'url': 'http://bar/like/3'},
}]
ACTIVITY = {
  'id': '1',
  'object': {
    'id': '1',
    'tags': LIKES + REACTIONS + SHARES,
  },
}
COMMENT = {
  'objectType': 'comment',
  'content': 'A ☕ reply',
  'id': 'tag:fake.com:123456',
  'published': '2012-12-05T00:58:26+00:00',
  'url': 'https://fake.com/123456',
  'inReplyTo': [{
    'id': 'tag:fake.com:123',
    'url': 'https://fake.com/123',
  }],
}
POST = {
  'objectType': 'activity',
  'verb': 'post',
  'id': 'tag:fake.com:123#post',
  'object': COMMENT,
}
UPDATE = {
  'objectType': 'activity',
  'verb': 'update',
  'id': 'tag:fake.com:123456#update',
  'object': COMMENT,
}
DELETE_OF_ID = {
  'objectType': 'activity',
  'verb': 'delete',
  'id': 'tag:fake.com:123456#delete',
  'object': COMMENT['id'],
}
EVENT = {
  'id': 'tag:fake.com:246',
  'objectType': 'event',
  'displayName': 'Homebrew Website Club',
  'url': 'https://facebook.com/246',
  'author': {'displayName': 'Host', 'id': 'tag:fake.com,2013:666'},
}
RSVP_YES = {
  'id': 'tag:fake.com:246_rsvp_11500',
  'objectType': 'activity',
  'verb': 'rsvp-yes',
  'actor': {'displayName': 'Aaron P', 'id': 'tag:fake.com,2013:11500'},
  'url': 'https://facebook.com/246#11500',
}
RSVP_NO = {
  'objectType': 'activity',
  'verb': 'rsvp-no',
  'actor': {'displayName': 'Ryan B'},
  'url': 'https://facebook.com/246',
}
RSVP_MAYBE = {
  'id': 'tag:fake.com:246_rsvp_987',
  'objectType': 'activity',
  'verb': 'rsvp-maybe',
  'actor': {'displayName': 'Foo', 'id': 'tag:fake.com,2013:987'},
  'url': 'https://facebook.com/246#987',
}
INVITE = {
  'id': 'tag:fake.com:246_rsvp_555',
  'objectType': 'activity',
  'verb': 'invite',
  'actor': {'displayName': 'Host', 'id': 'tag:fake.com,2013:666'},
  'object': {'displayName': 'Invit Ee', 'id': 'tag:fake.com,2013:555'},
  'url': 'https://facebook.com/246#555',
}
RSVPS = [RSVP_YES, RSVP_NO, RSVP_MAYBE, INVITE]
EVENT_WITH_RSVPS = copy.deepcopy(EVENT)
EVENT_WITH_RSVPS.update({
  'attending': [RSVP_YES['actor']],
  'notAttending': [RSVP_NO['actor']],
  'maybeAttending': [RSVP_MAYBE['actor']],
  'invited': [INVITE['object']],
})
LIKE = {
  'id': 'tag:fake.com:001_liked_by_222',
  'url': 'http://plus.google.com/001#liked-by-222',
  'objectType': 'activity',
  'verb': 'like',
  'object': {'url': 'http://plus.google.com/001'},
  'author': {
    'kind': 'plus#person',
    'id': 'tag:fake.com:222',
    'displayName': 'Alice',
    'url': 'https://profiles.google.com/alice',
    'image': {'url': 'https://alice/picture'},
  },
}
FOLLOW = {
  'id': 'tag:fake.com:333',
  'objectType': 'activity',
  'verb': 'follow',
  'actor': ACTOR['id'],
  'object': 'https://www.realize.be/',
}
FOLLOW_WITH_ACTOR = copy.deepcopy(FOLLOW)
FOLLOW_WITH_ACTOR['actor'] = ACTOR
FOLLOW_WITH_OBJECT = copy.deepcopy(FOLLOW)
FOLLOW_WITH_OBJECT['object'] = ACTOR


class As1Test(testutil.TestCase):

  def test_trim_nulls_contentMap(self):
    self.assertEqual({
      'verb': 'post',
      'object': {'contentMap': {'da': ''}},
    }, as1.trim_nulls({
      'verb': 'post',
      'content': '',
      'object': {'contentMap': {'da': ''}},
      'contentMap': {},
    }))

  def test_is_public(self):
    self.assertIsNone(as1.is_public(None))

    for obj in (
        {'to': [{'objectType': 'unknown'}]},
        {'to': [{'objectType': 'unknown'},
                {'objectType': 'unknown'}]},
        {'to': [{'alias': 'xyz'},
                {'objectType': 'unknown'}]},
        {'to': [{'objectType': ['unknown']}]},
    ):
      with self.subTest(obj=obj):
        self.assertIsNone(as1.is_public(obj))
        self.assertIsNone(as1.is_public({'object': obj}))

    for obj in (
        {},
        {'privacy': 'xyz'},
        {'to': [{'objectType': 'group', 'alias': '@unlisted'}]},
        {'to': [{'objectType': 'group', 'alias': '@public'}]},
        {'to': [{'objectType': 'group', 'alias': '@private'},
                {'objectType': 'group', 'alias': '@public'}]},
        {'to': [{'alias': '@public'},
                {'alias': '@private'}]},
    ):
      with self.subTest(obj=obj):
        self.assertTrue(as1.is_public(obj))
        self.assertTrue(as1.is_public({'object': obj}))

    self.assertFalse(as1.is_public({
      'to': [{'objectType': 'group', 'alias': '@unlisted'}],
    }, unlisted=False))

    for verb in 'post', 'update', 'delete':
      for to in None, [{'id': 'https://www.w3.org/ns/activitystreams#Public'}]:
        with self.subTest(verb=verb, to=to):
          activity = {
            'objectType': 'activity',
            'verb': verb,
            'to': to,
            'object': {'to': ['did:bob']},
          }
          self.assertFalse(as1.is_public(activity))

          activity['object']['objectType'] = 'person'
          self.assertTrue(as1.is_public(activity))

    for obj in (
        {'to': [{}]},
        {'to': ['someone']},
        {'to': [{'objectType': 'group'}]},
        {'to': [{'objectType': 'group', 'alias': '@private'}]},
        {'to': [{'objectType': 'group', 'alias': 'xyz'}]},
        {'to': [{'alias': 'xyz'}]},
        {'to': [{'alias': 'xyz'},
                {'alias': '@private'}]},
        {'to': [{'objectType': 'group'},
                {'alias': 'xyz'},
                {'alias': '@private'}]},
    ):
      with self.subTest(obj=obj):
        self.assertFalse(as1.is_public(obj))
        self.assertFalse(as1.is_public({'object': obj}))

  def test_recipient_if_dm(self):
    actor = {
      'id': 'https://alice',
      'followers': 'http://the/follow/ers',
      'following': 'http://the/follow/ing',
    }

    # for obj in (
    #     None,
    #     {},
    #     {'to': [{'objectType': 'unknown'}]},
    #     {'to': [{'objectType': 'unknown'}, {'objectType': 'unknown'}]},
    #     {'to': [{'alias': '@public'}]},
    #     {'to': [{'alias': '@unlisted'}]},
    #     {'to': ['did:eve'],
    #      'cc': ['did:bob']},
    #     {'to': ['did:eve'],
    #      'bcc': ['did:bob']},
    #     {'to': ['did:eve'],
    #      'bto': ['did:bob']},
    #     {'to': [{'id': 'https://www.w3.org/ns/activitystreams#Public'},
    #             {'objectType': 'group', 'alias': '@public'}]},
    #     {'to': [{'id': 'https://www.w3.org/ns/activitystreams#Public'}]},
    #     {'to': 'https://www.w3.org/ns/activitystreams#Public'},
    #     # not a note
    #     {'objectType': 'person', 'to': 'http://recip'},
    #     # not creates
    #     {
    #       'objectType': 'activity',
    #       'verb': 'update',
    #       'object': {'to': ['http://bob']},
    #     },
    #     {
    #       'objectType': 'activity',
    #       'verb': 'delete',
    #       'object': {'to': ['http://bob']},
    #     },
    #     ):
    #   with self.subTest(obj=obj):
    #     self.assertIsNone(as1.recipient_if_dm(obj))
    #     self.assertIsNone(as1.recipient_if_dm(obj, actor=actor))
    #     self.assertFalse(as1.is_dm(obj))
    #     self.assertFalse(as1.is_dm(obj, actor=actor))

    # # followers/ing collections
    # for obj in (
    #     {'to': 'http://the/follow/ers'},
    #     {'to': 'http://the/follow/ers', 'objectType': 'note'},
    #     {'to': ['http://the/follow/ers']},
    #     {'to': ['http://the/follow/ing']},
    #     {'to': [{'id': 'http://the/follow/ers'}]},
    # ):
    #   with self.subTest(obj=obj):
    #     self.assertTrue(as1.recipient_if_dm(obj))
    #     self.assertIsNone(as1.recipient_if_dm(obj, actor=actor))
    #     self.assertIsNone(as1.recipient_if_dm({**obj, 'author': actor}))
    #     self.assertIsNone(as1.recipient_if_dm({
    #       'objectType': 'activity',
    #       'verb': 'post',
    #       'object': {**obj, 'author': actor},
    #     }))

    # # /followers, /following heuristic
    # for obj in (
    #     {'to': 'http://the/followers'},
    #     {'to': ['http://the/followers']},
    #     {'to': ['http://the/following']},
    #     {'to': [{'id': 'http://the/followers'}]},
    # ):
    #   with self.subTest(obj=obj):
    #     self.assertIsNone(as1.recipient_if_dm(obj))
    #     self.assertIsNone(as1.recipient_if_dm(obj, actor=actor))
    #     self.assertIsNone(as1.recipient_if_dm({**obj, 'author': actor}))

    # self.assertEqual('http://bob', as1.recipient_if_dm({'to': ['http://bob']}, actor))
    # self.assertTrue('http://bob', as1.is_dm({'to': ['http://bob']}, actor))

    # reply = {
    #   'inReplyTo': 'http://orig',
    #   'to': ['http://bob'],
    # }
    # self.assertEqual('http://bob', as1.recipient_if_dm(reply, actor))
    # self.assertTrue('http://bob', as1.is_dm(reply, actor))

    reply = {
      'inReplyTo': 'http://orig',
      'cc': ['http://bob'],
    }
    self.assertEqual('http://bob', as1.recipient_if_dm(reply, actor))
    self.assertTrue('http://bob', as1.is_dm(reply, actor))

    reply['objectType'] = 'comment'
    self.assertEqual('http://bob', as1.recipient_if_dm(reply, actor))
    self.assertTrue('http://bob', as1.is_dm(reply, actor))

    create = {
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'to': ['http://bob'],
      },
    }
    self.assertEqual('http://bob', as1.recipient_if_dm(create, actor))
    self.assertTrue('http://bob', as1.is_dm(create, actor))

    self.assertEqual('bob', as1.recipient_if_dm({'to': ['bob']}, actor))
    self.assertEqual('did:bob', as1.recipient_if_dm({'to': ['did:bob']}, actor))
    self.assertEqual('did:bob', as1.recipient_if_dm({
      'object': {'to': ['did:bob']},
      'to': ['did:bob'],
    }))
    self.assertEqual('did:bob', as1.recipient_if_dm({
      'objectType': 'activity',
      'verb': 'post',
      'object': {'to': ['did:bob']},
    }))

    # self DM is still DM I guess
    self.assertEqual('http://alice',
                     as1.recipient_if_dm({'to': ['http://alice']}, actor))

  def test_is_audience(self):
    for val in (
        None,
        '',
        {},
        'unknown',
        'did:user',
        'user.com',
        'http://user.com/',
        'http://mas.to/@user',
    ):
      with self.subTest(val=val):
        self.assertFalse(as1.is_audience(val))

    for val in (
        'Public',
        'as:Public',
        '@public',
        '@unlisted',
        '@private',
        'https://www.w3.org/ns/activitystreams#Public',
        'https://www.w3.org/ns/xyz',
        'http://mas.to/@user/followers',
    ):
      with self.subTest(val=val):
        self.assertTrue(as1.is_audience(val))

  def test_activity_changed(self):
    fb_post = copy.deepcopy(ACTIVITY)
    fb_post['object']['updated'] = '2016-01-02T00:00:00+00:00'
    fb_post_edited = copy.deepcopy(fb_post)
    fb_post_edited['object']['updated'] = '2016-01-02T00:58:26+00:00'

    fb_comment = COMMENT
    fb_comment_edited = copy.deepcopy(fb_comment)
    fb_comment_edited['published'] = '2016-01-02T00:58:26+00:00'

    gp_like = LIKE
    gp_like_edited = copy.deepcopy(gp_like)
    gp_like_edited['author'] = ACTOR

    for before, after in (({}, {}),
                          ({'x': 1}, {'y': 2}),
                          ({'to': None}, {'to': ''}),
                          ({'objectType': 'note'}, {'objectType': ['note']}),
                          ({'objectType': ['note', 'x']}, {'objectType': 'note'}),
                          ({'object': {'objectType': 'note'}},
                           {'object': {'objectType': ['note', 'x']}}),
                          (fb_post, fb_post_edited),
                          (fb_comment, fb_comment_edited),
                          (gp_like, gp_like_edited)):
      self.assertFalse(as1.activity_changed(before, after, log=True),
                       f'{before}\n{after}')

    fb_comment_edited_inReplyTo = copy.deepcopy(fb_comment_edited)
    fb_comment_edited_inReplyTo['inReplyTo'].append({
      'id': 'tag:fake.com:000000000000000',
      'url': 'https://www.facebook.com/000000000000000',
    })
    fb_comment_edited['content'] = 'new content'
    gp_like_edited['to'] = [{'objectType':'group', 'alias':'@private'}]

    fb_invite = INVITE
    self.assertEqual('invite', fb_invite['verb'])
    fb_rsvp = RSVP_YES

    for before, after in ((fb_comment, fb_comment_edited),
                          (fb_comment, fb_comment_edited_inReplyTo),
                          (gp_like, gp_like_edited),
                          ({'objectType': 'note'}, {'objectType': ['article', 'note']}),
                          (fb_invite, fb_rsvp)):
      self.assertTrue(as1.activity_changed(before, after, log=True),
                      f'{before}\n{after}')

    self.assertFalse(as1.activity_changed(
      fb_comment, fb_comment_edited_inReplyTo, inReplyTo=False, log=True))

  def test_activity_changed_in_reply_to_author_name(self):
    first = copy.copy(COMMENT)
    first['inReplyTo'][0]['author'] = copy.deepcopy(ACTOR)

    second = copy.copy(COMMENT)
    second['inReplyTo'][0]['author'] = copy.deepcopy(ACTOR)
    second['inReplyTo'][0]['author']['displayName'] = 'other'
    self.assertFalse(as1.activity_changed(first, second, log=True))

  def test_append_in_reply_to(self):
    fb_comment_before = copy.deepcopy(COMMENT)
    fb_comment_after_same = copy.deepcopy(fb_comment_before)
    as1.append_in_reply_to(fb_comment_before,fb_comment_after_same)
    self.assertEqual(COMMENT, fb_comment_before)
    self.assertEqual(COMMENT, fb_comment_after_same)

    fb_comment_after_diff = copy.deepcopy(fb_comment_before)
    fb_comment_after_targ = copy.deepcopy(fb_comment_before)
    fb_comment_after_diff['inReplyTo'] = ['new']
    fb_comment_after_targ['inReplyTo'] = fb_comment_after_diff.get('inReplyTo')+fb_comment_before.get('inReplyTo')
    as1.append_in_reply_to(fb_comment_before,fb_comment_after_diff)
    self.assertEqual(fb_comment_after_targ,fb_comment_after_diff)

  def test_add_rsvps_to_event(self):
    event = copy.deepcopy(EVENT)
    as1.add_rsvps_to_event(event, [])
    self.assert_equals(EVENT, event)

    as1.add_rsvps_to_event(event, RSVPS)
    self.assert_equals(EVENT_WITH_RSVPS, event)

  def test_get_rsvps_from_event(self):
    self.assert_equals([], as1.get_rsvps_from_event(EVENT))
    self.assert_equals(RSVPS, as1.get_rsvps_from_event(EVENT_WITH_RSVPS))

  def test_get_rsvps_from_event_bad_id(self):
    event = copy.deepcopy(EVENT)
    for id in None, 'not_a_tag_uri':
      event['id'] = id
      self.assert_equals([], as1.get_rsvps_from_event(event))

  def test_get_rsvps_from_event_actor_is_string_id(self):
    event = copy.deepcopy(EVENT)
    event['attending'] = ['https://example.com/id/42']
    self.assert_equals([{
      'objectType': 'activity',
      'id': 'tag:fake.com:246_rsvp_https://example.com/id/42',
      'verb': 'rsvp-yes',
      'actor': 'https://example.com/id/42',
      'url': 'https://facebook.com/246#https://example.com/id/42',
    }], as1.get_rsvps_from_event(event))

  def check_original_post_discovery(self, obj, originals, mentions=None,
                                    **kwargs):
    got = as1.original_post_discovery({'object': obj}, **kwargs)
    self.assert_equals(originals, got[0])
    self.assert_equals(mentions or [], got[1])

  @testutil.head_returns_200
  def test_original_post_discovery(self):
    check = self.check_original_post_discovery

    # noop
    obj = {
      'objectType': 'article',
      'displayName': 'article abc',
      'url': 'http://example.com/article-abc',
      'tags': [],
    }
    check(obj, [])

    # attachments and tags become upstreamDuplicates
    check({'tags': [{'url': 'http://a', 'objectType': 'article'},
                    {'url': 'http://b'}],
           'attachments': [{'url': 'http://c', 'objectType': 'mention'}]},
          ['http://a/', 'http://b/', 'http://c/'])

    check({'tags': [{'url': 'http://a', 'objectType': ['article', 'note']}]},
          ['http://a/'])

    # non-article objectType
    urls = [{'url': 'http://x.com/y', 'objectType': 'image'}]
    check({'attachment': urls}, [])
    check({'tags': urls}, [])

    # permashortcitations
    check({'content': 'x (not.at end) y (at.the end)'}, ['http://at.the/end'])
    check({'content': 'x ((foo.com/1)'}, ['http://foo.com/1'])

    # merge with existing tags
    obj.update({
      'content': 'x http://baz/3 yyyy',
      'attachments': [{'objectType': 'article', 'url': 'http://foo/1'}],
      'tags': [{'objectType': 'article', 'url': 'http://bar/2'}],
    })
    check(obj, ['http://foo/1', 'http://bar/2', 'http://baz/3'])

    # links become upstreamDuplicates
    check({'content': 'asdf http://first ooooh http://second qwert'},
          ['http://first/', 'http://second/'])
    check({'content': 'x http://existing y',
           'upstreamDuplicates': ['http://existing']},
          ['http://existing/'])

    # leading parens used to cause us trouble
    check({'content': 'Foo (http://snarfed.org/xyz)'}, ['http://snarfed.org/xyz'])

    # don't duplicate http and https
    check({'content': 'X http://mention Y https://both Z http://both2',
           'upstreamDuplicates': ['http://upstream', 'http://both', 'https://both2']},
          ['http://upstream/', 'https://both/', 'https://both2/', 'http://mention/'])

    # don't duplicate PSCs and PSLs with http and https
    for scheme in 'http', 'https':
      url = scheme + '://foo.com/1'
      check({'content': 'x (foo.com/1)', 'tags': [{'url': url}]}, [url])

    check({'content': 'x (foo.com/1)', 'attachments': [{'url': 'http://foo.com/1'}]},
          ['http://foo.com/1'])
    check({'content': 'x (foo.com/1)', 'tags': [{'url': 'https://foo.com/1'}]},
          ['https://foo.com/1'])

    # exclude ellipsized URLs
    for ellipsis in '...', '…':
      url = 'foo.com/1' + ellipsis
      check({'content': f'x ({url})',
             'attachments': [{'objectType': 'article', 'url': 'http://' + url}]},
            [])

    # exclude ellipsized PSCs and PSLs
    for separator in '/', ' ':
      for ellipsis in '...', '…':
        check({'content': f'x (ttk.me{separator}123{ellipsis})'}, [])

    # domains param
    obj = {
      'content': 'x http://me.x.y/a y',
      'upstreamDuplicates': ['http://me.x.y/b'],
      'attachments': [{'url': 'http://me.x.y/c'}],
      'tags': [{'url': 'http://me.x.y/d'}],
    }
    links = ['http://me.x.y/a', 'http://me.x.y/b', 'http://me.x.y/c', 'http://me.x.y/d']
    check(obj, links)
    for domains in [], ['me.x.y'], ['foo', 'x.y']:
      check(obj, links, domains=domains)

    check(obj, [], mentions=links, domains=['e.x.y', 'not.me.x.y', 'alsonotme'])

    # utm_* query params
    check({'content': 'asdf http://other/link?utm_source=x&utm_medium=y&a=b qwert',
           'upstreamDuplicates': ['http://or.ig/post?utm_campaign=123']},
          ['http://or.ig/post', 'http://other/link?a=b'])

    # invalid URLs
    check({'upstreamDuplicates': [''],
           'tags': [{'url': 'http://bad]'}]},
          [])

    # bookmarks should include targetUrl
    check({'targetUrl': 'http://or.ig/'}, ['http://or.ig/'])

  @patch.object(util.session, 'head', side_effect=[
    requests_response('', redirected_url='http://a'),
    requests_response('', redirected_url='http://b'),
  ])
  def test_original_post_discovery_max_redirect_fetches(self, mock_head):
    obj = {
      'content': 'asdf http://other/link qwert',
      'upstreamDuplicates': ['http://sho.rt/post', 'http://next/post'],
    }

    self.check_original_post_discovery(
      obj, ['http://a/', 'http://b/', 'http://next/post'], max_redirect_fetches=2)

    # only the first two candidates are resolved; http://next/post is over the limit
    self.assertCountEqual(['http://other/link', 'http://sho.rt/post'],
                          [call.args[0] for call in mock_head.call_args_list])

  @patch.object(util.session, 'head', side_effect=lambda url, **kwargs:
                requests_response('', redirected_url={
                  'http://other/link': 'http://other/link/redirected',
                  'http://sho.rt/post': 'http://or.ig/post/redirected',
                }[url]))
  def test_original_post_discovery_follow_redirects_false(self, _):
    obj = {
      'content': 'asdf http://other/link qwert',
      'upstreamDuplicates': ['http://sho.rt/post'],
    }
    originals = ['http://sho.rt/post', 'http://or.ig/post/redirected']
    mentions = ['http://other/link', 'http://other/link/redirected']

    check = self.check_original_post_discovery
    check(obj, originals + mentions)
    check(obj, originals, mentions=mentions, domains=['or.ig'])
    check(obj, ['http://or.ig/post/redirected', 'http://other/link/redirected'],
          include_redirect_sources=False)

  @testutil.head_returns_200
  def test_original_post_discovery_excludes(self):
    """Should exclude reserved hosts, non-http(s) URLs, and missing domains."""
    obj = {
      'content': 'foo',
      'upstreamDuplicates': [
        'http://sho.rt/post',
        # local
        'http://localhost',
        'http://other/link',
        'http://y.example/path'
        # reserved
        'https://x.test/',
        # not http
        'file://foo.com/Ryan/.npmrc'
        'git@github.com:snarfed/granary.git',
        '/home/ryan/foo',
        'mailto:x@y.z',
        # missing domain
        'http:///foo/bar',
        'file:///Users/Ryan/.npmrc',
      ],
    }
    self.check_original_post_discovery(
      obj, ['http://sho.rt/post'], include_reserved_hosts=False)

  @testutil.head_returns_200
  def test_original_post_discovery_exclude_hosts(self):
    obj = {
      'content': 'http://other/link https://x.test/ http://y.example/path',
      'upstreamDuplicates': ['http://localhost', 'http://sho.rt/post'],
    }
    self.check_original_post_discovery(
      obj, ['http://sho.rt/post'], include_reserved_hosts=False)

  def test_prefix_urls(self):
    for field in 'image', 'stream':
      with self.subTest(field):
        BEFORE = lambda: copy.deepcopy({field: {'url': 'xyz'}})
        AFTER = lambda: copy.deepcopy({field: {'url': 'abcxyz'}})
        activity = {
          'actor': BEFORE(),
          'object': {
            'author': BEFORE(),
            'replies': {'items': [BEFORE(), BEFORE(), AFTER()]},
            'attachments': [BEFORE(), {'author': BEFORE()}],
            'tags': [BEFORE(), {'actor': BEFORE()}],
          },
        }
        as1.prefix_urls(activity, field, 'abc')
        self.assert_equals({
          'actor': AFTER(),
          'object': {
            'author': AFTER(),
            'replies': {'items': [AFTER(), AFTER(), AFTER()]},
            'attachments': [AFTER(), {'author': AFTER()}],
            'tags': [AFTER(), {'actor': AFTER()}],
          },
        }, activity)

      # handle string values ok
      obj = {'image': 'val'}
      as1.prefix_urls(obj, 'image', 'pre-')
      self.assert_equals({'image': 'pre-val'}, obj)

      obj = {
        'image': ['first', {'url': 'second'}],
      }
      as1.prefix_urls(obj, 'image', 'pre-')
      self.assert_equals({
        'image': ['pre-first', {'url': 'pre-second'}],
      }, obj)

      # handle non-dicts ok
      obj = {
        'actor': 'abc',
        'object': 'xyz',
      }
      orig = copy.copy(obj)
      as1.prefix_urls(obj, 'image', 'pre')
      self.assert_equals(orig, obj)

  def test_object_urls(self):
    for expected, actor in (
        ([], {}),
        ([], {'displayName': 'foo'}),
        ([], {'url': None, 'urls': []}),
        (['http://foo'], 'http://foo'),
        (['http://foo'], {'url': 'http://foo'}),
        (['http://foo'], {'urls': [{'value': 'http://foo'}]}),
        (['http://foo', 'https://bar', 'http://baz'], {
          'url': 'http://foo',
          'urls': [{'value': 'https://bar'},
                   {'value': 'http://foo'},
                   {'value': 'http://baz'},
          ],
        }),
        (['https://www.jvt.me/img/profile.jpg'], {
          'url': {
            'value': 'https://www.jvt.me/img/profile.jpg',
            'alt': "Jamie Tanna's profile image",
          },
        }),
        # FEP-fffd proxy links only count if they're web pages
        (['http://foo', 'https://bar'], {
          'url': 'http://foo',
          'urls': [
            {'value': 'at://did:plc:alice', 'rel': 'alternate'},
            {'value': 'nostr:npub123', 'rel': 'canonical'},
            {'value': 'https://inst/alice', 'rel': 'canonical'},
            {
              'value': 'https://inst/users/alice',
              'rel': 'alternate',
              'mimeType': 'application/activity+json',
            },
            {'value': 'https://bar', 'rel': 'canonical', 'mimeType': 'text/html'},
          ],
        }),
        # url field is list, invalid AS1, but we can be forgiving
        (['http://one', 'http://two', 'http://three'], {
          'url': ['http://one', 'http://two'],
          'urls': ['http://three'],
        }),
    ):
      self.assertEqual(expected, as1.object_urls(actor))

  def test_merge_urls(self):
    home = {'displayName': 'Home', 'value': 'https://alice.com'}
    blog = {'displayName': 'Blog', 'value': 'https://alice.blog/'}

    for expected, urls, new in (
        ([], [], []),
        (['http://foo'], ['http://foo'], []),
        ([blog], [], [blog]),
        # replaces matching URLs, ignoring trailing slash, keeps order, appends
        # new ones
        (['https://bsky.app/profile/alice.com', home, blog],
         ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
         [home, blog]),
        # replaces matching dicts too
        ([home], [{'value': 'https://alice.com/'}], [home]),
        # skips URLs it can't parse
        (['https://[bad', blog], ['https://[bad'], [blog, 'https://[bad2']),
    ):
      with self.subTest(urls=urls, new=new):
        orig_urls = copy.deepcopy(urls)
        self.assertEqual(expected, as1.merge_urls(urls, new))
        self.assertEqual(orig_urls, urls)

  def test_merge_thread_replies(self):
    # a <= b <= c <= d. a and c are in activities_by_id
    a = {'id': 'a', 'object': {'id': 'a'}}
    c = {'id': 'c', 'object': {'id': 'c', 'replies': {'items': [{'id': 'd'}]}}}

    as1.merge_thread_replies({'a': a, 'c': c}, [
      ([{'id': 'a'}, {'id': 'b'}], [{'id': 'c'}, {'id': 'd'}]),
    ])

    self.assertEqual({
      'id': 'a',
      'object': {
        'id': 'a',
        'replies': {'items': [{'id': 'b'}, {'id': 'c'}, {'id': 'd'}]},
      },
    }, a)
    self.assertEqual({
      'id': 'c',
      'object': {'id': 'c', 'replies': {'items': [{'id': 'd'}]}},
    }, c)

  def test_merge_thread_replies_existing_replies_multiple_threads(self):
    # b and c are both replies to a
    a = {
      'id': 'a',
      'object': {
        'replies': {'items': [{'id': 'b', 'content': 'old'}, {'id': 'x'}]},
      },
    }

    as1.merge_thread_replies({'a': a}, [
      ([{'id': 'a'}], [{'id': 'b', 'content': 'new'}, {'id': 'd'}]),
      ([{'id': 'a'}], [{'id': 'c'}, {'id': 'e'}]),
      ([{'id': 'other'}], [{'id': 'f'}]),
      ([], [{'id': 'g'}]),
    ])

    self.assertEqual({
      'id': 'a',
      'object': {
        'replies': {
          'items': [
            {'id': 'b', 'content': 'new'},
            {'id': 'c'},
            {'id': 'd'},
            {'id': 'e'},
            {'id': 'x'},
          ],
        },
      },
    }, a)

  def test_get_ids(self):
    for expected, obj in (
        ([], {}),
        ([], {'y': 'a'}),
        ([], {'x': ''}),
        ([], {'x': {}}),
        ([], {'x': {'foo': 'bar'}}),
        ([], {'x': [{}, '']}),
        (['b'], {'x': 'b'}),
        (['b'], {'y': 'a', 'x': 'b'}),
        (['b'], {'x': ['', 'b']}),
        (['b'], {'x': {'id': 'b'}}),
        (['b'], {'x': {'url': 'b'}}),
        (['b'], {'x': {'id': 'b', 'url': 'c'}}),
        (['b'], {'x': [{}, 'b']}),
        (['b'], {'x': [{'id': 'b'}, '']}),
        (['b'], {'x': [{'url': {'value': 'b'}}, '']}),
        (['b', 'd'], {'x': ['b', 'd']}),
        (['b', 'd'], {'x': [{'id': 'b'}, {'url': 'd'}]}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, sorted(as1.get_ids(obj, 'x')), obj)

  def test_get_object(self):
    for expected, obj in (
        ({}, None),
        ({}, {}),
        ({}, []),
        ({}, {'f': None}),
        ({}, {'f': {}}),
        ({'id': 'x'}, {'f': 'x'}),
        ({'y': 'z'}, {'f': {'y': 'z'}}),
        ({'id': 'x'}, {'f': ['x']}),
        ({'y': 'z'}, {'f': [{'y': 'z'}]}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.get_object(obj, 'f'))

    x = {'object': {'id': 1}}
    got = as1.get_object(x, copy=True)
    self.assertEqual({'id': 1}, got)
    assert got is not x['object']

  def test_get_objects(self):
    for expected, obj in (
        ([], None),
        ([], {}),
        ([], []),
        ([], {'f': None}),
        ([], {'f': {}}),
        ([], {'f': []}),
        ([{'id': 'x'}], {'f': 'x'}),
        ([{'id': 'x'}], {'f': ['x']}),
        ([{'y': 'z'}], {'f': {'y': 'z'}}),
        ([{'y': 'z'}], {'f': [{'y': 'z'}]}),
        ([{'id': 'x'}, {'y': 'z'}], {'f': ['x', {'y': 'z'}]}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.get_objects(obj, 'f'))

    x = {'object': [{'id': 1}, 2]}
    got = as1.get_objects(x, copy=True)
    self.assertEqual([{'id': 1}, {'id': 2}], got)
    assert got[0] is not x['object'][0]

  def test_object_type(self):
    for expected, obj in (
        (None, {}),
        ('note', {'objectType': 'note'}),
        ('like', {'verb': 'like'}),
        ('like', {'objectType': 'activity', 'verb': 'like'}),
        (None, {'objectType': []}),
        ('person', {'objectType': ['person']}),
        ('person', {'objectType': ['person', 'place']}),
        ('like', {'objectType': ['activity'], 'verb': 'like'}),
        ('like', {'objectType': [], 'verb': 'like'}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.object_type(obj))

  def test_get_owner(self):
    with self.assertRaises(ValueError):
      as1.get_owner('x')

    for expected, obj in (
        (None, None),
        (None, {}),
        (None, {'x': 'y'}),
        ('a', {'author': 'a'}),
        ('a', {'actor': 'a'}),
        ('a', {'author': 'a', 'actor': 'b'}),
        ('a', {'objectType': 'note', 'author': 'a', 'actor': 'b'}),
        ('b', {'objectType': 'activity', 'author': 'a', 'actor': 'b'}),
        ('b', {'verb': 'like', 'author': 'a', 'actor': 'b'}),
        ('a', {'verb': 'like', 'author': 'a'}),
        ('b', {'verb': 'like', 'actor': {'id': 'b'}}),
        ('a', {'author': {'id': 'a'}}),
        ('a', {'author': {'url': 'a'}}),
        ('a', {'id': 'a', 'objectType': 'organization'}),
        ('a', {'id': 'a', 'objectType': ['organization', 'place']}),
        ('a', {'id': 'a', 'objectType': 'group', 'author': 'b'}),
        (None, {'x': 'y', 'objectType': 'organization'}),
        (None, {'verb': 'post', 'object': {}}),
        ('a', {'verb': 'post', 'object': {'author': 'a'}}),
        ('a', {'verb': 'update', 'object': {'actor': 'a'}}),
        ('abc', {'verb': 'delete', 'object': {'author': {'id': 'abc'}}}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.get_owner(obj))

  def test_get_owners(self):
    with self.assertRaises(ValueError):
      as1.get_owners('x')

    for expected, obj in (
        ([], None),
        ([], {}),
        ([], {'x': 'y'}),
        (['a'], {'author': 'a'}),
        (['a'], {'actor': 'a'}),
        (['a', 'b'], {'author': 'a', 'actor': 'b'}),
        (['a', 'b'], {'author': ['a', {'id': 'b'}]}),
        (['a', 'b', 'c'], {'objectType': 'note', 'author': ['a', 'b'], 'actor': 'c'}),
        (['b', 'a'], {'objectType': 'activity', 'author': 'a', 'actor': 'b'}),
        (['b', 'a'], {'verb': 'like', 'author': 'a', 'actor': 'b'}),
        (['a'], {'id': 'a', 'objectType': 'person'}),
        (['a', 'b'], {'id': 'a', 'objectType': 'person', 'author': 'b'}),
        ([], {'x': 'y', 'objectType': 'organization'}),
        ([], {'verb': 'post', 'object': {}}),
        (['a', 'b'], {'verb': 'post', 'object': {'author': 'a', 'actor': 'b'}}),
        (['c'], {'verb': 'update', 'actor': 'c', 'object': {'author': 'a'}}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.get_owners(obj))

  def test_targets(self):
    for expected, obj in [
        ([], None),
        ([], {}),
        ([], {'id': 'a'}),
        ([], {'object': 'a'}),
        ([], {'object': {'id': 'a'}}),
        ([], {'objectType': 'note', 'id': 'a'}),
        ([], {'verb': 'post', 'id': 'a', 'object': 'b'}),
        ([], {'verb': 'post', 'id': 'a', 'object': {'id': 'b'}}),
        ([], {'verb': 'update', 'id': 'a', 'object': 'b'}),
        ([], {'verb': 'delete', 'id': 'a', 'object': 'b'}),
        (['x'], {'verb': 'like', 'id': 'a', 'object': 'x'}),
        (['x'], {'verb': 'react', 'id': 'a', 'object': 'x'}),
        (['x'], {'verb': 'react', 'id': 'a', 'object': {'id': 'x'}}),
        (['x'], {'verb': 'react', 'id': 'a', 'object': {'url': 'x'}}),
        (['x'], {'id': 'a', 'inReplyTo': 'x'}),
        (['x'], {'id': 'a', 'inReplyTo': {'id': 'x'}}),
        (['x'], {'id': 'a', 'inReplyTo': {'url': 'x'}}),
        (['x'], {
          'verb': 'post',
          'id': 'a',
          'object': {'id': 'b', 'inReplyTo': 'x'},
        }),
        (['x'], {
          'verb': 'update',
          'id': 'a',
          'object': {'id': 'b', 'inReplyTo': 'x'},
        }),
        (['x'], {
          'verb': 'delete',
          'id': 'a',
          'object': {'id': 'b', 'inReplyTo': 'x'},
        }),
        (['x'], {'attachments': [{'objectType': 'note', 'id': 'x'}]}),
        (['x'], {
          'verb': 'post',
          'id': 'a',
          'object': {'attachments': [{'objectType': 'note', 'id': 'x'}]},
        }),
        (['x'], {
          'verb': 'share',
          'id': 'a',
          'object': 'x',
        }),
        (['y'], {
          'verb': 'share',
          'id': 'a',
          'object': {
            'id': 'y',
            'inReplyTo': 'x',
            'tags': [
              {'objectType': 'link', 'url': 'z'},
              {'objectType': 'mention', 'url': 'w'},
            ],
            'attachments': [{'objectType': 'note', 'id': 'v'}],
          },
        }),
        (['y'], {
          'verb': 'like',
          'id': 'a',
          'object': {'id': 'y', 'tags': [{'objectType': 'link', 'url': 'z'}]},
        }),
        (['b', 'x'], {
          'verb': 'undo',
          'id': 'a',
          'object': {'verb': 'share', 'id': 'b', 'object': 'x'},
        }),
        (['b', 'x'], {
          'verb': 'accept',
          'id': 'a',
          'object': {'verb': 'follow', 'id': 'b', 'object': 'x'},
        }),
        (['x', 'y'], {'tags': ['x', 'y']}),
        (['x', 'y'], {'tags': [{'id': 'x'}, {'url': 'y'}]}),
        (['x', 'y'], {'tags': [{'id': 'x'}, {'url': 'y'}]}),
        (['x'], {'tags': [{'url': 'x', 'objectType': 'mention'}]}),
        ([], {'tags': [{'url': 'x', 'objectType': 'tag'}]}),
        ([], {'tags': [{'url': 'x', 'objectType': 'hashtag'}]}),
        (['x', 'y'], {'verb': 'post', 'tags': ['x', 'y']}),
        (['x', 'y'], {'verb': 'update', 'tags': ['x', 'y']}),
        (['x', 'y'], {'verb': 'delete', 'tags': ['x', 'y']}),
        (['http://x', 'http://x/'], {
          'verb': 'delete',
          'tags': ['http://x', 'http://x/'],
        }),
    ]:
      with self.subTest(expected=expected, obj=obj):
        self.assertCountEqual(expected, as1.targets(obj))

  def test_get_rel_links(self):
    alternate = {'value': 'at://did:plc:alice', 'rel': 'alternate'}
    canonical = {'value': 'nostr:npub1alice', 'rel': 'canonical', 'mimeType': 'x/y'}

    for obj, expected in (
        (None, []),
        ({}, []),
        ({'url': 'http://foo'}, []),
        ({'urls': ['http://foo', {'value': 'http://bar'}]}, []),
        ({'url': alternate}, [alternate]),
        ({'url': alternate, 'urls': [alternate, 'http://foo', canonical]},
         [alternate, canonical]),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.get_rel_links(obj))

  def test_get_rel_links_filter(self):
    alternate = {'value': 'at://did:plc:alice', 'rel': 'alternate'}
    canonical = {'value': 'nostr:npub1alice', 'rel': 'canonical'}

    self.assertEqual([canonical], as1.get_rel_links({
      'urls': [alternate, canonical],
    }, rels=('canonical',)))

  def test_get_rel_links_other_rel(self):
    me = {'value': 'http://foo', 'rel': 'me'}
    alternate = {'value': 'at://did:plc:alice', 'rel': 'alternate'}

    self.assertEqual([alternate], as1.get_rel_links({'urls': [me, alternate]}))
    self.assertEqual([me], as1.get_rel_links({'urls': [me, alternate]},
                                             rels=('me',)))

  def test_get_rel_links_no_value(self):
    alternate = {'value': 'at://did:plc:alice', 'rel': 'alternate'}

    self.assertEqual([alternate], as1.get_rel_links({
      'urls': [{'rel': 'alternate'}, {'value': '', 'rel': 'canonical'}, alternate],
    }))

  def test_get_rel_links_includes_self(self):
    self_link = {'value': 'http://foo', 'rel': 'canonical'}
    alternate = {'value': 'at://did:plc:alice', 'rel': 'alternate'}

    self.assertEqual([self_link, alternate], as1.get_rel_links({
      'id': 'http://foo',
      'urls': [self_link, alternate],
    }))

  def test_get_rel_links_url_prefixes_mime_types(self):
    at = {'value': 'at://did:plc:alice', 'rel': 'alternate'}
    nostr = {'value': 'nostr:npub1alice', 'rel': 'canonical'}
    ap = {
      'value': 'http://inst/alice',
      'rel': 'alternate',
      'mimeType': 'application/activity+json',
    }
    obj = {'urls': [at, nostr, ap]}

    for kwargs, expected in (
        ({}, [at, nostr, ap]),
        ({'url_prefixes': ('at://', 'did:')}, [at]),
        ({'mime_types': ('application/activity+json',)}, [ap]),
        ({'url_prefixes': ('nostr:',), 'mime_types': ('application/activity+json',)},
         [nostr, ap]),
        ({'url_prefixes': ('at://',), 'mime_types': ()}, [at]),
        ({'url_prefixes': (), 'mime_types': ('application/activity+json',)}, [ap]),
        ({'url_prefixes': ()}, []),
        ({'mime_types': ()}, []),
        ({'url_prefixes': (), 'mime_types': ()}, []),
        ({'url_prefixes': ('foo:',), 'mime_types': ('x/y',)}, []),
    ):
      with self.subTest(kwargs=kwargs):
        self.assertEqual(expected, as1.get_rel_links(obj, **kwargs))

  def test_get_rel_links_url_prefixes_rels(self):
    nostr = {'value': 'nostr:npub1alice', 'rel': 'canonical'}

    self.assertEqual([], as1.get_rel_links(
      {'urls': [nostr]}, rels=('alternate',), url_prefixes=('nostr:',)))

  def test_get_url(self):
    for obj, expected in (
        (None, ''),
        ('', ''),
        ('foo', 'foo'),
        ({'url': 'foo'}, 'foo'),
        ({'url': ['foo', 'bar']}, 'foo'),
        ({'url': {'value': 'foo'}}, 'foo'),
        ({'url': {'value': 'at://did:plc:alice', 'rel': 'canonical'}}, ''),
        ({'urls': [
          {'value': 'https://inst/users/alice', 'rel': 'canonical'},
          'http://foo',
        ]}, 'http://foo'),
    ):
      with self.subTest(expected=expected, obj=obj):
        self.assertEqual(expected, as1.get_url(obj))

  def test_quoted_posts(self):
    for obj in (
        {},
        {'attachments': [{
          'objectType': 'note',
        }]},
        {'attachments': [{
          'objectType': 'image',
          'id': 'x',
        }]},
    ):
      self.assertEqual([], as1.quoted_posts(obj))

    for obj in (
        {'attachments': [{
          'objectType': 'note',
          'id': 'x',
        }]},
        {'verb': 'post',
         'object': {
           'attachments': [{
             'objectType': 'note',
             'id': 'x',
           }]},
         },
        # no id, fall back to url
        {'attachments': [{
          'objectType': 'note',
          'url': 'x',
        }]},
        # id takes precedence over url
        {'attachments': [{
          'objectType': 'note',
          'id': 'x',
          'url': 'y',
        }]},
        {'attachments': [{
          'objectType': ['note', 'article'],
          'id': 'x',
        }]},
    ):
      self.assertEqual(['x'], as1.quoted_posts(obj))

    self.assertEqual(['x', 'z'], as1.quoted_posts({
      'attachments': [{
        'objectType': 'note',
        'id': 'x',
      }, {
        'objectType': 'article',
        'id': 'y',
      }, {
        'objectType': 'note',
        'id': 'z',
      }],
    }))

  def test_mentions(self):
    for obj in (
        {},
        {'tags': [{
          'objectType': 'mention',
        }]},
        {'tags': [{
          'objectType': 'image',
          'url': 'x',
        }]},
    ):
      self.assertEqual([], as1.mentions(obj))

    for obj in (
        {'tags': [{
          'objectType': 'mention',
          'url': 'x',
        }]},
        {'verb': 'post',
         'object': {
           'tags': [{
             'objectType': 'mention',
             'url': 'x',
           }]},
         },
        {'tags': [{
          'objectType': ['mention', 'person'],
          'url': 'x',
        }]},
    ):
      self.assertEqual(['x'], as1.mentions(obj))

    self.assertEqual(['x', 'z'], as1.mentions({
      'tags': [{
        'objectType': 'mention',
        'url': 'x',
      }, {
        'objectType': 'article',
        'url': 'y',
      }, {
        'objectType': 'mention',
        'url': 'z',
      }],
    }))

  def test_snippet(self):
    for expected, obj in (
        ('', {}),
        ('', {'objectType': 'person', 'displayName': 'Alice'}),
        ('hello', {'objectType': 'note', 'content': 'hello'}),
        ('hello', {'objectType': 'note', 'content': '<p>hello</p>'}),
        ('hello', {'objectType': ['note', 'place'], 'content': 'hello'}),
        ('hello', {
          'objectType': 'note',
          'summary': 'a content warning',
          'content': 'hello',
        }),
        ('a name', {'objectType': 'note', 'displayName': 'a name'}),
        ('a title', {'objectType': 'article', 'displayName': 'a title'}),
        ('a title', {
          'objectType': 'article',
          'displayName': 'a title',
          'content': 'hello',
        }),
        ('a summary', {
          'objectType': 'article',
          'summary': '<p>a summary</p>',
          'content': 'hello',
        }),
        ('replied to http://x : a title', {
          'objectType': 'article',
          'displayName': 'a title',
          'inReplyTo': {'url': 'http://x'},
        }),
        ('Party', {
          'objectType': 'event',
          'displayName': 'Party',
          'content': 'come one, come all',
        }),
        ('come one, come all', {
          'objectType': 'event',
          'content': 'come one, come all',
        }),
        ('hello', {
          'objectType': 'activity',
          'verb': 'post',
          'object': {'objectType': 'note', 'content': 'hello'},
        }),
        ('replied to http://x : hello', {
          'objectType': 'comment',
          'content': 'hello',
          'inReplyTo': [{'id': 'tag:x', 'url': 'http://x'}],
        }),
        ('replied to tag:x : hello', {
          'objectType': 'note',
          'content': 'hello',
          'inReplyTo': 'tag:x',
        }),
        ('quoted http://x : hello', {
          'objectType': 'note',
          'content': 'hello',
          'attachments': [{'objectType': 'note', 'url': 'http://x'}],
        }),
        ('replied to http://x, quoted http://y : hello', {
          'objectType': 'note',
          'content': 'hello',
          'inReplyTo': {'url': 'http://x'},
          'attachments': [{'objectType': 'note', 'url': 'http://y'}],
        }),
        ('liked http://x', {'verb': 'like', 'object': 'http://x'}),
        ('liked http://x', {
          'objectType': 'activity',
          'verb': 'like',
          'object': {'id': 'tag:x', 'url': 'http://x'},
        }),
        ('reposted http://x', {'verb': 'share', 'object': 'http://x'}),
        ('followed http://x', {'verb': 'follow', 'object': 'http://x'}),
        ('blocked http://x', {'verb': 'block', 'object': 'http://x'}),
        ('unfollowed http://x', {'verb': 'stop-following', 'object': 'http://x'}),
        ('deleted http://x', {'verb': 'delete', 'object': 'http://x'}),
        ('is attending http://x', {'verb': 'rsvp-yes', 'object': 'http://x'}),
        ('', {'verb': 'foo', 'object': 'http://x'}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.snippet(obj))

  def test_expand_tags_plain_text_bare_mention(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': 'you.com',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': 'you.com',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_plain_text_adjacent_mentions(self):
    obj = {
      'objectType': 'note',
      'content': '@alice\n@bob.example @eve',
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': '@alice',
      'startIndex': 0,
      'length': 6,
    }, {
      'objectType': 'mention',
      'displayName': '@bob.example',
      'startIndex': 7,
      'length': 12,
    }, {
      'objectType': 'mention',
      'displayName': '@eve',
      'startIndex': 20,
      'length': 4,
    }], obj.get('tags'))

  def test_expand_tags_plain_text_hashtag(self):
    obj = {
      'objectType': 'note',
      'content': 'foo #hache-☕ bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'hache-☕',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': 'hache-☕',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_list_object_types(self):
    obj = {
      'objectType': ['note', 'article'],
      'content': 'foo #hache-☕ bar',
      'tags': [{
        'objectType': ['hashtag', 'tag'],
        'displayName': 'hache-☕',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': ['hashtag', 'tag'],
      'displayName': 'hache-☕',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_plain_text_url(self):
    obj = {
      'objectType': 'note',
      'content': 'foo http://example.com/bar bar',
      'tags': [{
        'objectType': 'article',
        'url': 'http://example.com/bar',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'article',
      'url': 'http://example.com/bar',
      'startIndex': 4,
      'length': 22,
    }], obj.get('tags'))

  def test_expand_tags_html_content_does_nothing(self):
    obj = {
      'objectType': 'note',
      'content': '<p>foo <a href="http://example.com">@you.com</a> bar</p>',
    }
    as1.expand_tags(obj)
    self.assertNotIn('tags', obj)

  def test_expand_tags_dont_overlap_existing_tag(self):
    article_tag = {
        'objectType': 'article',
        'startIndex': 4,
        'length': 8,
    }
    obj = {
      'objectType': 'note',
      'content': 'x @alice #hash bar',
      'tags': [article_tag],
    }
    as1.expand_tags(obj)
    self.assertEqual([article_tag], obj['tags'])

  def test_expand_tags_existing_tag_guess_index(self):
    obj = {
      'objectType': 'note',
      'content': 'foo #hache-☕ bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'hache-☕',
      }],
    }
    as1.expand_tags(obj)
    # should have inferred the index for the existing tag
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': 'hache-☕',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_existing_tag_with_index_unchanged(self):
    obj = {
      'objectType': 'note',
      'content': 'foo #hache-☕ bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'hache-☕',
        'startIndex': 4,
        'length': 10,
      }],
    }
    as1.expand_tags(obj)
    # should not have changed the existing tag with index
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': 'hache-☕',
      'startIndex': 4,
      'length': 10,
    }], obj.get('tags'))

  def test_expand_tags_post_activity(self):
    obj = {
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'content': 'foo @you.com bar',
        'tags': [{
          'objectType': 'mention',
          'displayName': 'you.com',
        }],
      },
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': 'you.com',
      'startIndex': 4,
      'length': 8,
    }], obj['object'].get('tags'))

  def test_expand_tags_mention_case_insensitive(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @YOU.COM bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': 'you.com',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': 'you.com',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_mention_with_server_suffix(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@you.com@bsky.brid.gy',
      }],
    }
    as1.expand_tags(obj)
    # should find @you.com part
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': '@you.com@bsky.brid.gy',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_mention_no_displayName(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'http://example.com/you',
      }],
    }
    as1.expand_tags(obj)
    # without displayName, can't infer index
    self.assertEqual([{
      'objectType': 'mention',
      'url': 'http://example.com/you',
    }, {
      'objectType': 'mention',
      'displayName': '@you.com',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_mention_at_beginning(self):
    obj = {
      'objectType': 'note',
      'content': '@shreyanjain.net hello there',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@shreyanjain.net@bsky.brid.gy',
        'url': 'did:plc:foo',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': '@shreyanjain.net@bsky.brid.gy',
      'url': 'did:plc:foo',
      'startIndex': 0,
      'length': 16,
    }], obj.get('tags'))

  def test_expand_tags_hashtag_special_chars(self):
    obj = {
      'objectType': 'note',
      'content': 'test',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'a**b(',
      }],
    }
    as1.expand_tags(obj)
    # can't find hashtag with special chars that aren't in content
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': 'a**b(',
    }], obj.get('tags'))

  def test_expand_tags_multiple_tags(self):
    obj = {
      'objectType': 'note',
      'content': 'foo #bar @you.com http://example.com baz',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'bar',
      }, {
        'objectType': 'mention',
        'displayName': 'you.com',
      }, {
        'objectType': 'article',
        'url': 'http://example.com',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': 'bar',
      'startIndex': 4,
      'length': 4,
    }, {
      'objectType': 'mention',
      'displayName': 'you.com',
      'startIndex': 9,
      'length': 8,
    }, {
      'objectType': 'article',
      'url': 'http://example.com',
      'startIndex': 18,
      'length': 18,
    }], obj.get('tags'))

  def test_expand_tags_mention_with_at_prefix(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@you.com',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': '@you.com',
      'startIndex': 4,
      'length': 8,
    }], obj.get('tags'))

  def test_expand_tags_mention_username_tag_webfinger_address_content(self):
    obj = {
      'objectType': 'note',
      'content': f'foo @bar@in.st baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@bar',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': f'foo @bar@in.st baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@bar',
        'startIndex': 4,
        'length': 10,
      }],
    }, obj)

  def test_expand_tags_mention_username_content_webfinger_address_tag(self):
    obj = {
      'objectType': 'note',
      'content': f'foo @bar baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@bar@in.st',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': f'foo @bar baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@bar@in.st',
        'startIndex': 4,
        'length': 4,
      }],
    }, obj)

  def test_expand_tags_mention_webfinger_address_invalid_regex(self):
    obj = {
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': '[bar@in.st',
      }],
    }
    expected = copy.deepcopy(obj)
    as1.expand_tags(obj)
    self.assertEqual(expected, obj)

  def test_expand_tags_mention_webfinger_address_escapes_regex(self):
    obj = {
      'objectType': 'note',
      'content': 'foo @aab baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '(a+)+b@in.st',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'foo @aab baz',
      'tags': [{
        'objectType': 'mention',
        'displayName': '(a+)+b@in.st',
      }, {
        'objectType': 'mention',
        'displayName': '@aab',
        'startIndex': 4,
        'length': 4,
      }],
    }, obj)

  def test_expand_tags_hashtag_with_hash_prefix(self):
    obj = {
      'objectType': 'note',
      'content': 'foo #bar baz',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': '#bar',
      }],
    }
    as1.expand_tags(obj)
    self.assertEqual([{
      'objectType': 'hashtag',
      'displayName': '#bar',
      'startIndex': 4,
      'length': 4,
    }], obj.get('tags'))

  def test_expand_tags_not_found_in_content(self):
    obj = {
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'mention',
        'displayName': 'nothere',
      }],
    }
    as1.expand_tags(obj)
    # tag not found in content, no index added
    self.assertEqual([{
      'objectType': 'mention',
      'displayName': 'nothere',
    }], obj.get('tags'))

  def test_expand_tags_article_url_not_found_in_content(self):
    obj = {
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'article',
        'url': 'http://nothere.com',
      }],
    }
    orig = copy.deepcopy(obj)
    as1.expand_tags(obj)
    self.assertEqual(orig, obj)

  def test_expand_tags_article_overlapping_existing_tag(self):
    obj = {
      'objectType': 'note',
      'content': 'foo http://example.com bar',
      'tags': [{
        'objectType': 'mention',
        'startIndex': 3,
        'length': 17,
      }, {
        'objectType': 'article',
        'url': 'http://example.com',
      }],
    }
    orig = copy.deepcopy(obj)
    as1.expand_tags(obj)
    self.assertEqual(orig, obj)

  def test_expand_tags_no_displayName_no_objectType(self):
    obj = {
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'url': 'http://example.com',
      }],
    }
    orig = copy.deepcopy(obj)
    as1.expand_tags(obj)
    self.assertEqual(orig, obj)

  def test_aspect_ratio(self):
    for obj, expected in (
        ({'width': 123, 'height': 456}, (123, 456)),
        ({'width': '123', 'height': '456'}, (123, 456)),
        ({'width': 123.0, 'height': 456.0}, (123, 456)),
        ({}, None),
        ({'width': 123}, None),
        ({'width': 0, 'height': 456}, None),
        ({'width': -1, 'height': 456}, None),
        ({'width': 12.5, 'height': 456}, None),
        ({'width': 'foo', 'height': 456}, None),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, as1.aspect_ratio(obj))

  def test_is_html(self):
    for obj in (
        {'content_is_html': True},
        {'content': 'foo', 'content_is_html': True},
        {'content': '<p>foo bar</p>'},
        {'content': 'foo <a href="...">bar</a> baz'},
        {'content': 'foo &lt; bar'},
    ):
      with self.subTest(obj=obj):
        self.assertTrue(as1.is_html(obj, 'content'))

    for obj in (
        {},
        {'summary': 'foo'},
        {'content': None},
        {'content': ''},
        {'content': 'foo'},
        {'content': '<p>foo</p>', 'content_is_html': False},
        # < > & chars alone aren't HTML without a real tag or entity
        {'content': 'a < b'},
        {'content': 'a > b'},
        {'content': 'AT&T'},
    ):
      with self.subTest(obj=obj):
        self.assertFalse(as1.is_html(obj, 'content'))

  def test_add_tags_for_html_content_links_mentions(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo">@bar</a>',
    }
    obj_with_tag = {  # because postprocess_object modifies obj
      **obj,
      'tags': [{
        'objectType': 'mention',
        'url': 'http://foo',
        'displayName': '@bar',
      }],
    }
    as1.add_tags_for_html_content_links(obj)
    self.assert_equals(obj_with_tag, obj)

  def test_add_tags_for_html_content_link_mention_domain(self):
    obj = {
      'objectType': 'note',
      'content': 'foo <a href="https://bsky.brid.gy/">@bsky.brid.gy</a> bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'bsky.brid.gy',
        'displayName': '@bsky.brid.gy@bsky.brid.gy'
      }],
    }
    as1.add_tags_for_html_content_links(obj)
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo <a href="https://bsky.brid.gy/">@bsky.brid.gy</a> bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'bsky.brid.gy',
        'displayName': '@bsky.brid.gy@bsky.brid.gy'
      }],
    }, obj)

  def test_add_tags_for_html_content_links_webfinger(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo">@bar@inst</a>',
    }
    obj_with_tag = {  # because postprocess_object modifies obj
      **obj,
      'tags': [{
        'objectType': 'mention',
        'url': 'http://foo',
        'displayName': '@bar@inst',
      }],
    }
    as1.add_tags_for_html_content_links(obj)
    self.assert_equals(obj_with_tag, obj)

  def test_add_tags_for_html_content_links_mention_existing_tag(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo">@bar</a>',
      'tags': [{
        'objectType': 'mention',
        'url': 'http://other/link',
        'displayName': '@bar',
      }],
    }
    expected = copy.deepcopy(obj)  # because postprocess_object modifies obj
    as1.add_tags_for_html_content_links(obj)
    self.assert_equals(expected, obj)

  def test_add_tags_for_html_content_links_existing_tag_webfinger_user_vs_server(self):
    for in_content, name in (
        ('@bar', '@bar@inst'),
        ('@bar@inst', '@bar'),
    ):
      with self.subTest(in_content=in_content, name=name):
        obj = {
          'objectType': 'note',
          'content': f'hi <a href="http://foo">{in_content}</a>',
          'tags': [{
            'objectType': 'mention',
            'url': 'http://other/link',
            'displayName': name,
          }],
        }
        expected = copy.deepcopy(obj)  # because postprocess_object modifies obj
        as1.add_tags_for_html_content_links(obj)
        self.assert_equals(expected, obj)

  def test_add_tags_for_html_content_links_hashtag(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">#hashtag</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">#hashtag</a>',
      'tags': [{
        'objectType': 'hashtag',
        'url': 'http://foo.com',
        'displayName': '#hashtag',
      }],
    }, obj)

  def test_add_tags_for_html_content_links_regular_link(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">some text</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">some text</a>',
      'tags': [{
        'objectType': 'link',
        'url': 'http://foo.com',
        'displayName': 'some text',
      }],
    }, obj)

  def test_add_tags_for_html_content_links_empty_text(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com"></a> there',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com"></a> there',
      'tags': [],
    }, obj)

  def test_add_tags_for_html_content_links_whitespace_text(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">  </a> there',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">  </a> there',
      'tags': [],
    }, obj)

  def test_add_tags_for_html_content_links_multiple_links(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://one.com">@user</a> and <a href="http://two.com">#tag</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://one.com">@user</a> and <a href="http://two.com">#tag</a>',
      'tags': [{
        'objectType': 'mention',
        'url': 'http://one.com',
        'displayName': '@user',
      }, {
        'objectType': 'hashtag',
        'url': 'http://two.com',
        'displayName': '#tag',
      }],
    }, obj)

  def test_add_tags_for_html_content_links_plain_text_does_nothing(self):
    obj = {
      'objectType': 'note',
      'content': 'plain text',
    }
    orig = copy.deepcopy(obj)
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual(orig, obj)

  def test_add_tags_for_html_content_links_url_in_reply_to(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">link</a>',
      'inReplyTo': [{'url': 'http://foo.com'}],
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">link</a>',
      'inReplyTo': [{'url': 'http://foo.com'}],
      'tags': [],
    }, obj)

  def test_add_tags_for_html_content_links_invalid_url(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="not-a-url">link</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="not-a-url">link</a>',
      'tags': [],
    }, obj)

  def test_add_tags_for_html_content_links_multiword_link(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">multi word link</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">multi word link</a>',
      'tags': [{
        'objectType': 'link',
        'url': 'http://foo.com',
        'displayName': 'multi word link',
      }],
    }, obj)

  def test_add_tags_for_html_content_links_bracket_in_text(self):
    obj = {
      'objectType': 'note',
      'content': 'foo [bar] <a href="http://ba/z">baz</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'foo [bar] <a href="http://ba/z">baz</a>',
      'tags': [{
        'objectType': 'link',
        'url': 'http://ba/z',
        'displayName': 'baz',
      }],
    }, obj)

  @patch.object(util, 'beautifulsoup_parser', 'xml')
  def test_add_tags_for_html_content_links_placeholder_dropped_by_html2text(self):
    # When html2text drops the content containing a placeholder (eg because
    # the <a> was inside <script> and the xml parser was in use), the code
    # should not crash
    # https://github.com/snarfed/bridgy-fed/issues/1605
    # https://console.cloud.google.com/errors/detail/CMfnhrqN6ujaMA;time=P7D;locations=global?project=bridgy-federated
    obj = {
      'objectType': 'note',
      'content': '<script><a href="http://foo.com">link</a></script> text',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': '<script><a href="http://foo.com">link</a></script> text',
      'tags': [],
    }, obj)

  def test_add_tags_for_html_content_links_bracket_in_link_text(self):
    obj = {
      'objectType': 'note',
      'content': '<a href="http://post">ba](r</a>',
    }
    as1.add_tags_for_html_content_links(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': '<a href="http://post">ba](r</a>',
      'tags': [{
        'objectType': 'link',
        'url': 'http://post',
        'displayName': 'ba](r',
      }],
    }, obj)

  def test_convert_html_content_to_text_basic(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">link</a> there',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi link there',
      'content_is_html': False,
      'tags': [{
        'objectType': 'link',
        'url': 'http://foo.com',
        'displayName': 'link',
        'startIndex': 3,
        'length': 4,
      }],
    }, obj)

  def test_convert_html_content_to_text_hashtag(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">#hashtag</a> there',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi #hashtag there',
      'content_is_html': False,
      'tags': [{
        'objectType': 'hashtag',
        'url': 'http://foo.com',
        'displayName': '#hashtag',
        'startIndex': 3,
        'length': 8,
      }],
    }, obj)

  def test_convert_html_content_to_text_mention(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">@user</a> there',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi @user there',
      'content_is_html': False,
      'tags': [{
        'objectType': 'mention',
        'url': 'http://foo.com',
        'displayName': '@user',
        'startIndex': 3,
        'length': 5,
      }],
    }, obj)

  def test_convert_html_content_to_text_multiple_links(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://one.com">@user</a> and <a href="http://two.com">#tag</a>',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi @user and #tag',
      'content_is_html': False,
      'tags': [{
        'objectType': 'mention',
        'url': 'http://one.com',
        'displayName': '@user',
        'startIndex': 3,
        'length': 5,
      }, {
        'objectType': 'hashtag',
        'url': 'http://two.com',
        'displayName': '#tag',
        'startIndex': 13,
        'length': 4,
      }],
    }, obj)

  def test_convert_html_content_to_text_clears_existing_indices(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">link</a> there',
      'tags': [{
        'objectType': 'mention',
        'displayName': '@other',
        'startIndex': 10,
        'length': 5,
      }],
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi link there',
      'content_is_html': False,
      'tags': [{
        'objectType': 'mention',
        'displayName': '@other',
      }, {
        'objectType': 'link',
        'url': 'http://foo.com',
        'displayName': 'link',
        'startIndex': 3,
        'length': 4,
      }],
    }, obj)

  def test_convert_html_content_to_text_adds_indices_to_existing_link_tag(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">link</a> there',
      'tags': [{
        'objectType': 'link',
        'displayName': 'link',
        'url': 'http://foo.com',
      }],
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi link there',
      'content_is_html': False,
      'tags': [{
        'objectType': 'link',
        'url': 'http://foo.com',
        'displayName': 'link',
        'startIndex': 3,
        'length': 4,
      }],
    }, obj)

  def test_convert_html_content_to_text_bracket_in_text(self):
    obj = {
      'objectType': 'note',
      'content': 'foo [bar] <a href="http://ba/z">baz</a>',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'foo [bar] baz',
      'content_is_html': False,
      'tags': [{
        'objectType': 'link',
        'url': 'http://ba/z',
        'displayName': 'baz',
        'startIndex': 10,
        'length': 3,
      }],
    }, obj)

  def test_convert_html_content_to_text_bracket_in_link_text(self):
    obj = {
      'objectType': 'note',
      'content': '<a href="http://post">ba](r</a>',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'ba](r',
      'content_is_html': False,
      'tags': [{
        'objectType': 'link',
        'url': 'http://post',
        'displayName': 'ba](r',
        'startIndex': 0,
        'length': 5,
      }],
    }, obj)

  def test_convert_html_content_to_text_whitespace_link_text(self):
    obj = {
      'objectType': 'note',
      'content': 'hi <a href="http://foo.com">  </a> there',
    }
    as1.convert_html_content_to_text(obj)
    self.assertEqual({
      'objectType': 'note',
      'content': 'hi   there',
      'content_is_html': False,
      'tags': [],
    }, obj)

  def test_convert_html_content_to_text_plain_text_does_nothing(self):
    obj = {
      'objectType': 'note',
      'content': 'plain text',
    }
    orig = copy.deepcopy(obj)
    as1.convert_html_content_to_text(obj)
    self.assertEqual(orig, obj)

  def test_actor_name(self):
    self.assertEqual('Alice', as1.actor_name({'displayName': 'Alice'}))
    self.assertEqual('alice', as1.actor_name({'username': 'alice'}))
    self.assertEqual('Unknown', as1.actor_name({}))
    self.assertEqual('Unknown', as1.actor_name(None))
    self.assertEqual('Unknown', as1.actor_name('farcaster:fid:123'))
