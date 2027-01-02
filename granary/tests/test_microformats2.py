"""Unit tests for microformats2.py.

Most of the tests are in testdata/. This is just a few things that are too small
for full testdata tests.
"""
import copy
import re
from unittest.mock import patch

import mf2py
from webutil import testutil, util
from webutil.testutil import requests_response

from .. import microformats2


class Microformats2Test(testutil.TestCase):

  def test_to_as1_post_type_discovery(self):
    for prop, verb in ('like-of', 'like'), ('repost-of', 'share'):
      obj = microformats2.to_as1(
        {'type': ['h-entry'],
          'properties': {prop: ['http://foo/bar']}})
      self.assertEqual('activity', obj['objectType'])
      self.assertEqual(verb, obj['verb'])

  def test_to_as1_verb_require_of_suffix(self):
    for prop in 'like', 'repost':
      obj = microformats2.to_as1(
        {'type': ['h-entry'],
         'properties': {prop: ['http://foo/bar']}})
      self.assertNotIn('verb', obj)

  def test_to_as1_ignore_h_as(self):
    """https://github.com/snarfed/bridgy/issues/635"""
    obj = microformats2.to_as1({'type': ['h-entry', 'h-as-article']})
    self.assertEqual('note', obj['objectType'])

  def test_to_as1_ignore_bad_url(self):
    self.assertEqual({
      'objectType': 'note',
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {'url': ['not a url']},
    }))

  def test_to_as1_acct_url(self):
    self.assertEqual({
      'objectType': 'note',
      'url': 'acct:foo@bar.com',
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {'url': ['acct:foo@bar.com']},
    }))

  def test_to_as1_html_content_and_summary(self):
    for expected_content, expected_summary, value in (
        ('my html', 'my val', {'value': 'my val', 'html': 'my html'}),
        ('my html', None, {'html': 'my html'}),
        ('my val', 'my val', {'value': 'my val'}),
        ('my str', 'my str', 'my str'),
        (None, None, {})):
      obj = microformats2.to_as1({'properties': {'content': [value],
                                                         'summary': [value]}})
      self.assertEqual(expected_content, obj.get('content'))
      self.assertEqual(expected_summary, obj.get('summary'))

  def test_photo_property_is_not_url(self):
    """handle the case where someone (incorrectly) marks up the caption
    with p-photo
    """
    mf2 = {'properties':
           {'photo': ['the caption', 'http://example.com/image.jpg']}}
    obj = microformats2.to_as1(mf2)
    self.assertEqual([{'url': 'http://example.com/image.jpg'}], obj['image'])

  def test_to_as1_photo_property_has_no_url(self):
    """handle the case where the photo property is *only* text, not a url"""
    mf2 = {'properties':
           {'photo': ['the caption', 'alternate text']}}
    obj = microformats2.to_as1(mf2)
    self.assertFalse(obj.get('image'))

  def test_to_as1_video_stream(self):
    """handle the case where someone (incorrectly) marks up the caption
    with p-photo
    """
    mf2 = {'properties':
           {'video': ['http://example.com/video.mp4']}}
    obj = microformats2.to_as1(mf2)
    self.assertEqual([{'url': 'http://example.com/video.mp4'}], obj['stream'])

  def test_to_as1_quotation_of_becomes_note(self):
    """quotation-of h-cite attachments should get objectType note.

    https://github.com/snarfed/bridgy-fed/issues/1146
    """
    self.assert_equals({
      'objectType': 'note',
      'content': 'a quote post',
      'attachments': [{
        'objectType': 'note',
        'displayName': 'The quoted post title',
        'summary': 'Summary of quoted post',
        'url': 'https://social.example/post/1',
      }],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'content': ['a quote post'],
        'quotation-of': [{
          'type': ['h-cite'],
          'properties': {
            'url': ['https://social.example/post/1'],
            'name': ['The quoted post title'],
            'summary': ['Summary of quoted post'],
          },
        }],
      },
    }))

  def test_to_as1_quotation_of_url(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'a quote post',
      'attachments': [
        {'objectType': 'note', 'url': 'https://social.example/post/1'},
        {'objectType': 'note', 'url': 'https://social.example/post/2'},
      ],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'content': ['a quote post'],
        'quotation-of': [
          'https://social.example/post/1',
          'not a URL',
          {
            'type': ['h-cite'],
            'properties': {'url': ['https://social.example/post/2']},
          },
        ],
      },
    }))

  def test_to_as1_nested_compound_url_object(self):
    mf2 = {'properties': {
             'repost-of': [{
               'type': ['h-outer'],
               'properties': {
                 'url': [{
                   'type': ['h-inner'],
                   'properties': {'url': ['http://nested']},
                 }],
               },
             }],
           }}
    obj = microformats2.to_as1(mf2)
    self.assertEqual('http://nested', obj['object']['url'])

  def test_from_as1_html_summary(self):
    self.assert_equals([{'html': '<b>x</b> y', 'value': 'x y'}],
                       microformats2.from_as1({
                         'objectType': 'note',
                         'summary': '<b>x</b> y',
                       })['properties']['summary'])

    self.assert_equals(['x < y'], microformats2.from_as1({
      'objectType': 'note',
      'summary': 'x < y',
    })['properties']['summary'])

  def test_json_to_html_summary(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<div class="e-summary"><b>x</b> y</div>
<span class="p-name"></span>
<div class=""></div>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {'summary': [{'html': '<b>x</b> y', 'value': 'x y'}]},
    }))

    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<div class="p-summary">x &lt; y</div>
<span class="p-name"></span>
<div class=""></div>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {'summary': ['x < y']},
    }))

  def test_from_as1_unescapes_html_entities(self):
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {'content': [{
        'html': 'Entity &lt; <a href="http://my/link">link too</a>',
        'value': 'Entity < link too',
      }]},
     }, microformats2.from_as1({
       'verb': 'post',
       'object': {
        'content': 'Entity &lt; link too',
        'tags': [{'url': 'http://my/link', 'startIndex': 12, 'length': 8}]
       }
     }))

  def test_from_as1_note_with_context_in_reply_to(self):
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'content': ['@hey great post'],
        'in-reply-to': ['http://reply/target'],
      },
    }, microformats2.from_as1({
      'verb': 'post',
      'object': {
        'content': '@hey great post',
      },
      'context': {
        'inReplyTo': [{
          'url': 'http://reply/target',
        }],
      }}))

  def test_from_as1_note_with_in_reply_to_array_composite(self):
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'content': ['@hey great post'],
        'in-reply-to': ['http://reply/target'],
      },
    }, microformats2.from_as1({
      'content': '@hey great post',
      'inReplyTo': [{'url': 'http://reply/target'}],
    }))

  def test_from_as1_note_with_in_reply_to_single_id(self):
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'content': ['@hey great post'],
        'in-reply-to': ['http://reply/target'],
      },
    }, microformats2.from_as1({
      'content': '@hey great post',
      'inReplyTo': 'http://reply/target',
    }))

  def test_from_as1_note_with_in_reply_to_id_and_url(self):
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'content': ['@hey great post'],
        'in-reply-to': ['http://reply/id', 'http://reply/url'],
      },
    }, microformats2.from_as1({
      'content': '@hey great post',
      'inReplyTo': {
        'id': 'http://reply/id',
        'url': 'http://reply/url',
      },
    }))

  def test_from_as1_context_string(self):
    """Can happen for objects converted from AS2.

    e.g. https://console.cloud.google.com/errors/CLWDpPG37eirUw
    """
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'content': ['@hey great post'],
      },
    }, microformats2.from_as1({
      'verb': 'post',
      'object': {'content': '@hey great post'},
      'context': 'http://foo/bar',
      }))

  def test_from_as1_preserves_url_order(self):
    self.assertEqual({
      'type': ['h-card'],
      'properties': {
        'url': ['http://2', 'http://4', 'http://6'],
      },
    }, microformats2.from_as1({
      'objectType': 'person',
      'url': 'http://2',
      'urls': [{'value': 'http://4'},
               {'value': 'http://6'}],
    }))

  def test_from_as1_bare_string_image(self):
    """https://console.cloud.google.com/errors/detail/CKfZrvmnyZ2R-QE;time=P30D?project=bridgy-federated
    """
    self.assertEqual({
      'type': ['h-entry'],
      'properties': {
        'photo': ['https://the/pic'],
      },
    }, microformats2.from_as1({
      'objectType': 'comment',
      'attachments': [{
        'objectType': 'image',
        'image': 'https://the/pic'
      }],
    }))

  def test_object_to_html_note_with_in_reply_to(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
@hey great post
</div>
<a class="u-in-reply-to" href="http://reply/target"></a>
</article>
""", microformats2.object_to_html({
      'verb': 'post',
      'context': {
        'inReplyTo': [{
          'url': 'http://reply/target',
        }],
      },
      'object': {
        'content': '@hey great post',
      }
    }))

  def test_object_to_html_article_links_published(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<a href="http://post"><time class="dt-published" datetime="2012-02-22T20:26:41">2012-02-22T20:26:41</time></a>
<a class="p-name u-url" href="http://post">My title</a>
<div class="e-content">
my content
</div>
</article>
""", microformats2.object_to_html({
      'objectType': 'article',
      'displayName': 'My title',
      'url': 'http://post',
      'published': '2012-02-22T20:26:41',
      'content': 'my content',
    }))

  def test_render_content_link_with_image(self):
    obj = {
      'content': 'foo',
      'tags': [{
        'objectType': 'article',
        'url': 'http://link',
        'displayName': 'name',
        'image': {'url': 'http://image'},
      }]
    }

    self.assert_html_equals("""\
foo
<a class="tag" href="http://link">name</a>
""", microformats2.render_content(obj, render_attachments=False))

    self.assert_html_equals("""\
foo
<p>
<a class="link" href="http://link">
<img class="u-photo" src="http://image" alt="name" />
<span class="name">name</span>
</a>
</p>""", microformats2.render_content(obj, render_attachments=True))

  def test_render_content_multiple_image_attachments(self):
    obj = {
      'content': 'foo',
      'attachments': [
        {'objectType': 'image', 'image': {'url': 'http://1'}},
        {'objectType': 'image', 'image': {'url': 'http://2'}},
      ],
    }

    self.assert_equals('foo', microformats2.render_content(obj))

    self.assert_html_equals("""\
foo
<p>
<img class="u-photo" src="http://1" alt="" />
</p>
<p>
<img class="u-photo" src="http://2" alt="" />
</p>""", microformats2.render_content(obj, render_attachments=True))

  def test_render_content_render_image(self):
    self.assert_html_equals("""\
foo
<p>
<a class="link" href="http://obj">
<img class="u-photo" src="http://1/" alt="" />
</a>
</p>
""", microformats2.render_content({
      'content': 'foo',
      'url': 'http://obj',
      'image': 'http://1',
    }, render_image=True))

  def test_render_content_render_image_dedupes_render_attachments(self):
    self.assert_html_equals("""\
foo
<p>
<a class="link" href="http://obj">
<img class="u-photo" src="http://pic/1" alt="" />
</a>
</p>
<p>
<a class="link" href="http://obj">
<img class="u-photo" src="http://pic/2" alt="" />
</a>
</p>
<p>
<a class="link" href="http://obj">
<img class="u-photo" src="http://pic/3" alt="" />
</a>
</p>
""", microformats2.render_content({
      'content': 'foo',
      'url': 'http://obj',
      'image': [
        {'url': 'http://pic/1'},
        {'url': 'http://pic/2'},
      ],
      'attachments': [
        {'objectType': 'image', 'image': {'url': 'http://pic/1'}},
        {'objectType': 'image', 'image': {'url': 'http://pic/3'}},
      ],
    }, render_attachments=True, render_image=True))

  def test_render_content_attachment_image_list(self):
    self.assert_html_equals("""
<p>
<img class="u-photo" src="https://the/pic" alt="" />
</p>
""", microformats2.render_content({
      'attachments': [{
        'image': ['https://the/pic']
      }],
    }, render_attachments=True, render_image=True))

  def test_render_content_newlines_default_white_space_pre(self):
    self.assert_html_equals("""\
<div style="white-space: pre">foo
bar
<a href="http://baz">baz</a></div>
""", microformats2.render_content({
  'content': 'foo\nbar\nbaz',
  'tags': [{'url': 'http://baz', 'startIndex': 8, 'length': 3}]
}))

  def test_render_content_convert_newlines_to_brs(self):
    self.assert_html_equals("""\
foo<br />
bar<br />
<a href="http://baz">baz</a>
""", microformats2.render_content({
  'content': 'foo\nbar\nbaz',
  'tags': [{'url': 'http://baz', 'startIndex': 8, 'length': 3}]
}, white_space_pre=False))

  def test_render_content_plain_text_links_bare_urls(self):
    self.assert_equals(
      'foo <a href="http://bar.com/baz?x=y">http://bar.com/baz?x=y</a>, (<a href="https://biff.com/">https://biff.com/</a>). boff.com at://did:plc:abc/x',
      microformats2.render_content({
        'content': 'foo http://bar.com/baz?x=y, (https://biff.com/). boff.com at://did:plc:abc/x',
      }))

  def test_render_content_plain_text_links_bare_urls_and_tags(self):
    self.assert_equals(
      '<a href="http://a.com/">http://a.com/</a> <a href="http://bob.com/">@bob</a> <a href="http://full.com/b">http://b.com/</a> <a href="http://c.com/">http://c.com/</a>',
      microformats2.render_content({
        'content': 'http://a.com/ @bob http://b.com/ http://c.com/',
        'tags': [
          {'url': 'http://bob.com/', 'startIndex': 14, 'length': 4},
          {'url': 'http://full.com/b', 'startIndex': 19, 'length': 13},
        ],
      }))

  def test_render_content_plain_text_links_bare_urls_newlines(self):
    obj = {'content': 'foo\nhttp://bar.com/\nbaz'}
    self.assert_html_equals("""\
<div style="white-space: pre">foo
<a href="http://bar.com/">http://bar.com/</a>
baz</div>
""", microformats2.render_content(obj))
    self.assert_html_equals("""\
foo<br />
<a href="http://bar.com/">http://bar.com/</a><br />
baz
""", microformats2.render_content(obj, white_space_pre=False))

  def test_render_content_html_doesnt_link_bare_urls(self):
    for content in (
        '<p>foo http://bar.com/ <a href="http://baz.com/">http://baz.com/</a></p>',
        'foo &amp; http://bar.com/',
    ):
      with self.subTest(content=content):
        self.assert_equals(content, microformats2.render_content({
          'content': content,
        }))

  def test_render_content_omits_tags_without_urls(self):
    self.assert_html_equals("""\
foo
<a class="tag" aria-hidden="true" href="http://baj"></a>
<a class="tag" href="http://baz">baz</a>
""", microformats2.render_content({
      'content': 'foo',
      'tags': [
        {'displayName': 'bar'},
        {'url': 'http://baz', 'displayName': 'baz'},
        {'url': 'http://baj'},
      ],
    }))

  def test_render_content_location(self):
    self.assert_html_equals("""\
foo
<p>  <span class="p-location h-card">
  <a class="p-name u-url" href="http://my/place">My place</a>

</span>
</p>
""", microformats2.render_content({
        'content': 'foo',
        'location': {
          'displayName': 'My place',
          'url': 'http://my/place',
        }
      }))

  def test_render_content_synthesize_content(self):
    for verb, phrase in ('like', 'likes'), ('share', 'shared'):
      obj = {
        'verb': verb,
        'object': {'url': 'http://orig/post'},
      }
      self.assert_equals(f'<a href="http://orig/post">{phrase} this.</a>',
                         microformats2.render_content(obj, synthesize_content=True))
      self.assert_equals('',
                         microformats2.render_content(obj, synthesize_content=False))

      obj['content'] = 'Message from actor'
      for val in False, True:
        self.assert_equals(obj['content'],
                           microformats2.render_content(obj, synthesize_content=val))

  def test_render_content_video_audio(self):
    obj = {
      'content': 'foo',
      'attachments': [{
        'image': [{'url': 'http://im/age'}],
        'stream': [{'url': 'http://vid/eo'}],
        'objectType': 'video',
      }, {
        'stream': [{'url': 'http://aud/io'}],
        'objectType': 'audio',
      }],
    }

    self.assert_equals('foo', microformats2.render_content(obj))

    self.assert_html_equals("""\
foo
<p><video class="u-video" src="http://vid/eo" controls="controls" poster="http://im/age">Your browser does not support the video tag. <a href="http://vid/eo">Click here to view directly. <img src="http://im/age" /></a></video>
</p>
<p><audio class="u-audio" src="http://aud/io" controls="controls">Your browser does not support the audio tag. <a href="http://aud/io">Click here to listen directly.</a></audio>
</p>
""", microformats2.render_content(obj, render_attachments=True))

  def test_render_content_shared_object_attachments(self):
    share = {
      'verb': 'share',
      'object': {
        'content': 'foo',
        'attachments': [{
          'image': [{'url': 'http://im/age'}],
          'stream': [{'url': 'http://vid/eo'}],
          'objectType': 'video',
        }, {
          'stream': [{'url': 'http://aud/io'}],
          'objectType': 'audio',
        }],
      },
    }

    out = microformats2.render_content(share, render_attachments=True)
    self.assert_html_equals("""
Shared a post by foo
<p><video class="u-video" src="http://vid/eo" controls="controls" poster="http://im/age">Your browser does not support the video tag. <a href="http://vid/eo">Click here to view directly. <img src="http://im/age" /></a></video>
</p>
<p><audio class="u-audio" src="http://aud/io" controls="controls">Your browser does not support the audio tag. <a href="http://aud/io">Click here to listen directly.</a></audio>
</p>""", out)

  def test_render_content_quotes(self):
    obj = {
      'content': 'foo',
      'attachments': [{
        'objectType': 'note',
        'url': 'http://quoted/post',
        'content': 'bar<script>x()</script>',
        'author': {'displayName': 'Bob'},
        'attachments': [{
          'objectType': 'note',
          'content': 'baz',
        }],
      }, {
        'objectType': 'service',
        'displayName': 'my feed',
        'url': 'http://my/feed',
      }],
    }
    self.assert_equals('foo', microformats2.render_content(obj))

    expected = """\
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<span class="p-author h-card">
<span class="p-name">Bob</span>
</span>
<a class="u-url" href="http://quoted/post">quoted/post</a>
<div class="e-content p-name">
bar
</div>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
baz
</div>
</article>
</article>
</blockquote>
"""
    self.assert_html_equals(f"""\
foo
<p>
<a class="link" href="http://my/feed">
<span class="name">my feed</span>
</a>
</p>
{expected}""", microformats2.render_content(obj, render_attachments=True))

    self.assert_html_equals(f"""\
Shared a post by foo
<p>
<a class="link" href="http://my/feed">
<span class="name">my feed</span>
</a>
</p>
{expected}""", microformats2.render_content({
      'verb': 'share',
      'object': obj,
    }, render_attachments=True))

  def test_render_content_unicode_high_code_points(self):
    """Test Unicode high code point chars.

    The first three unicode chars in the content are the '100' emoji, which is a
    high code point, ie above the Basic Multi-lingual Plane (ie 16 bits). The
    emacs font i use doesn't render it, so it looks blank.

    First discovered in https://twitter.com/schnarfed/status/831552681210556416
    """
    self.assert_equals(
      '💯💯💯 (by <a href="https://twitter.com/itsmaeril">@itsmaeril</a>)',
      microformats2.render_content({
        'content': '💯💯💯 (by @itsmaeril)',
        'tags': [{
          'displayName': 'Maeril',
          'objectType': 'person',
          'startIndex': 8,
          'length': 10,
          'url': 'https://twitter.com/itsmaeril',
        }]}))

  def test_escape_html_attribute_values(self):
    obj = {
      'author': {
        'image': {'url': 'http://author-img'},
        'displayName': 'a " b \' c',
      },
      'attachments': [{
        'objectType': 'image',
        'image': {'url': 'http://att-img'},
        'displayName': 'd & e'}],
    }

    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<span class="p-author h-card">
<span class="p-name">a " b ' c</span>
<img class="u-photo" src="http://author-img" alt="" />
</span>
<span class="p-name"></span>
<div class="">
</div>
<img class="u-photo" src="http://att-img" alt="" />
</article>""", microformats2.object_to_html(obj))

    content = microformats2.render_content(obj, render_attachments=True)
    self.assert_html_equals("""\
<p>
<img class="u-photo" src="http://att-img" alt="d &amp; e" />
</p>""", content)

  def test_json_to_html_escapes_text(self):
    xss = '<b>x</b>"&'
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value="&lt;b&gt;x&lt;/b&gt;&quot;&amp;"></data>
<div class="p-summary">&lt;b&gt;x&lt;/b&gt;"&amp;</div>
<time class="dt-published" datetime="&lt;b&gt;">&lt;b&gt;</time>
<span class="p-name"><data class="p-rsvp" value="&lt;b&gt;">&lt;b&gt;x&lt;/b&gt;"&amp;</data></span>
<div class="e-content">
<i>ok</i>
</div>
<time class="dt-start">&lt;b&gt;</time>
<span class="u-category">&lt;b&gt;x&lt;/b&gt;"&amp;</span>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {
        'uid': [xss],
        'summary': [xss],
        'published': ['<b>'],
        'name': [xss],
        'rsvp': ['<b>'],
        'content': [{'value': 'ok', 'html': '<i>ok</i>'}],
        'start': ['<b>'],
        'category': [xss],
      },
    }))

  def test_hcard_to_html_escapes_text(self):
    xss = '<b>x</b>"&'
    self.assert_html_equals("""\
<span class="h-card">
<data class="p-uid" value="&lt;b&gt;x&lt;/b&gt;&quot;&amp;"></data>
<data class="p-numeric-id" value="&lt;b&gt;x&lt;/b&gt;&quot;&amp;"></data>
<span class="p-name">&lt;b&gt;x&lt;/b&gt;"&amp;</span>
<span class="p-nickname">&lt;b&gt;x&lt;/b&gt;"&amp;</span>
<img class="u-photo" src="http://pic" alt="&lt;b&gt;x&lt;/b&gt;&quot;&amp;" />
</span>
""", microformats2.hcard_to_html({
      'type': ['h-card'],
      'properties': {
        'uid': [xss],
        'numeric-id': [xss],
        'name': [xss],
        'nickname': [xss],
        'photo': [{'value': 'http://pic', 'alt': xss}],
      },
    }))

  def test_json_to_html_only_links_web_urls(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<a class="p-name u-url" href="http://ok"></a>
<div class="">
</div>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {
        'url': ['http://ok', 'javascript:alert(1)'],
        'in-reply-to': ['javascript:alert(2)'],
        'tag-of': ['javascript:alert(3)'],
        'like-of': ['javascript:alert(4)'],
        'photo': ['javascript:alert(5)'],
        'video': ['javascript:alert(6)'],
        'audio': ['javascript:alert(7)'],
      },
    }))

    self.assert_html_equals("""\
<span class="h-card">
<span class="p-name">alice</span>
</span>
""", microformats2.hcard_to_html({
      'type': ['h-card'],
      'properties': {
        'name': ['alice'],
        'url': ['javascript:alert(1)'],
        'photo': ['javascript:alert(2)'],
      },
    }))

  def test_render_content_escapes_and_only_links_web_urls(self):
    xss = '<b>x</b>"&'
    self.assert_html_equals("""\
hi @m
<p>
<img class="u-photo" src="http://img" alt="&lt;b&gt;x&lt;/b&gt;&quot;&amp;" />
<span class="name">&lt;b&gt;x&lt;/b&gt;"&amp;</span>
<span class="summary">&lt;b&gt;x&lt;/b&gt;"&amp;!</span>
</p>
<a class="p-category" href="http://h">&lt;b&gt;x&lt;/b&gt;"&amp;</a>
&lt;b&gt;x&lt;/b&gt;"&amp;
""", microformats2.render_content({
      'objectType': 'note',
      'content': 'hi @m',
      'tags': [{
        'objectType': 'mention',
        'url': 'javascript:alert(1)',
        'startIndex': 3,
        'length': 2,
      }, {
        'objectType': 'hashtag',
        'url': 'http://h',
        'displayName': xss,
      }, {
        'objectType': 'hashtag',
        'url': 'javascript:alert(2)',
        'displayName': xss,
      }],
      'attachments': [{
        'objectType': 'link',
        'displayName': xss,
        'summary': xss + '!',
        'url': 'javascript:alert(3)',
        'image': {'url': 'http://img'},
      }],
    }, render_attachments=True))

  def test_render_content_share_escapes_and_only_links_web_urls(self):
    xss = '<b>x</b>"&'
    self.assert_html_equals("""\
Shared &lt;b&gt;x&lt;/b&gt;"&amp; by
<span class="h-card">
<span class="p-name">&lt;b&gt;x&lt;/b&gt;"&amp;</span>
</span>
foo
""", microformats2.render_content({
      'objectType': 'activity',
      'verb': 'share',
      'object': {
        'url': 'javascript:alert(1)',
        'displayName': xss,
        'content': 'foo',
        'author': {'displayName': xss},
      },
    }))

  def test_render_content_share_truncates_original_content(self):
    self.assert_html_equals("""\
Shared a post by
<span class="h-card">
<span class="p-name">Alice</span>
</span>
one two three four five six seven eight nine ten eleven twelve thirteen...
""", microformats2.render_content({
      'objectType': 'activity',
      'verb': 'share',
      'object': {
        'content': 'one two three <a href="http://link">four</a> five six seven eight nine ten eleven twelve thirteen fourteen fifteen',
        'author': {'displayName': 'Alice'},
      },
    }))

  def test_activities_to_html_repost_no_name(self):
    self.assert_html_equals("""\
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body class="">
<article class="h-entry">
  <data class="p-uid" value="tag:example.com,2001:repost"></data>
  <div class="e-content">
    Shared <a href="http://orig">a post</a> by
    <span class="h-card">
      <span class="p-name">Alice</span>
    </span>
    foo
  </div>
  <article class="u-repost-of h-cite">
    <data class="p-uid" value=""></data>
    <span class="p-author h-card">
      <span class="p-name">Alice</span>
    </span>
    <a class="u-url" href="http://orig">orig</a>
    <div class="e-content p-name">
      foo
    </div>
  </article>
</article>
</body>
</html>
""", microformats2.activities_to_html([{
      'objectType': 'activity',
      'verb': 'share',
      'id': 'tag:example.com,2001:repost',
      'object': {
        'url': 'http://orig',
        'content': 'foo',
        'author': {'displayName': 'Alice'},
      },
    }]))

  def test_activities_to_html_escapes_body_class(self):
    self.assert_html_equals("""\
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body class="&quot;&gt;&lt;b&gt;">
</body>
</html>
""", microformats2.activities_to_html([], body_class='"><b>'))

  def test_mention_and_hashtag(self):
    self.assert_html_equals("""
<a class="p-category" href="http://c">c</a>
<a class="u-mention" aria-hidden="true" href="http://m"></a>""",
                       microformats2.render_content({
        'tags': [{'objectType': 'mention', 'url': 'http://m', 'displayName': 'm'},
                 {'objectType': 'hashtag', 'url': 'http://c', 'displayName': 'c'}],
      }))

  def test_tag_multiple_urls(self):
    expected_urls = ['http://1', 'https://2']
    expected_html = """\
<a class="tag" aria-hidden="true" href="http://1"></a>
<a class="tag" aria-hidden="true" href="https://2"></a>
"""
    for tag in ({'url': 'http://1',
                  'urls': [{'value': 'http://1'}, {'value': 'https://2'}]},
                {'url': 'http://1',
                 'urls': [{'value': 'https://2'}]},
                {'urls': [{'value': 'http://1'}, {'value': 'https://2'}]}):
      self.assert_equals(expected_urls,
                         microformats2.from_as1(tag)['properties']['url'],
                         tag)
      self.assert_equals(expected_html,
                         microformats2.render_content({'tags': [tag]}),
                         tag)

  def test_dont_render_images_inside_non_image_attachments(self):
    self.assert_equals('my content', microformats2.render_content({
       'content': 'my content',
       'attachments': [{
         'objectType': 'note',
         'image': {'url': 'http://attached/image'},
       }],
    }))

  def test_render_author_bare_string_actor(self):
    self.assert_html_equals("""
Shared a post by <span class="h-card">
<data class="p-uid" value="nostr:npub16cn..."></data>
nostr:npub16cn....
</span>
foo bar
""", microformats2.render_content({
      'id': 'nostr:nevent18dg...',
      'objectType': 'activity',
      'verb': 'share',
      'object': {
        'id': 'nostr:note1sa9...',
        'objectType': 'note',
        'content': 'foo bar',
        'author': 'nostr:npub16cn...',
      },
    }))

  def test_dont_stop_at_unknown_tag_type(self):
    obj = {'tags': [
      {'objectType': 'x', 'url': 'http://x'},
      {'objectType': 'person', 'url': 'http://p', 'displayName': 'p'}],
    }
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'category': [{
          'type': ['h-card'],
          'properties': {
            'name': ['p'],
            'url': ['http://p'],
          },
        }],
        'content': [{'html': '<a class="tag" aria-hidden="true" href="http://x"></a>'}],
      },
    }, microformats2.from_as1(obj))

  def test_attachments_to_children(self):
    obj = {'attachments': [
      {'objectType': 'note', 'url': 'http://p', 'displayName': 'p'},
      {'objectType': 'x', 'url': 'http://x'},
      {'objectType': 'article', 'url': 'http://a'},
      {'objectType': 'service', 'displayName': 'srv'},
    ]}

    self.assert_equals([{
      'type': ['u-quotation-of', 'h-cite'],
      'properties': {'url': ['http://p'], 'name': ['p']},
    }, {
      'type': ['h-cite'],
      'properties': {'url': ['http://a']},
    }, {
      'type': ['h-app'],
      'properties': {'name': ['srv']},
    }], microformats2.from_as1(obj)['children'])

    html = microformats2.object_to_html(obj)
    self.assert_multiline_in("""\
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>

<a class="p-name u-url" href="http://p">p</a>
<div class="">

</div>

</article>

<article class="h-cite">
<data class="p-uid" value=""></data>

<data class="p-name" value=""></data>
<a class="u-url" href="http://a">a</a>
<div class="">

</div>

</article>
""", html, ignore_blanks=True)

  def test_attachments_to_children_quote_post_note_id_becomes_url(self):
    obj = {'attachments': [{'objectType': 'note', 'id': 'http://p'}]}

    self.assert_equals([{
      'type': ['u-quotation-of', 'h-cite'],
      'properties': {
        'uid': ['http://p'],
        'url': ['http://p'],
      },
    }], microformats2.from_as1(obj)['children'])

  def test_attachments_to_children_quote_post_note_non_web_id(self):
    obj = {'attachments': [{
      'objectType': 'note',
      'id': 'nostr:abc',
      'url': 'http://p',
    }]}

    self.assert_equals([{
      'type': ['u-quotation-of', 'h-cite'],
      'properties': {
        'uid': ['nostr:abc'],
        'url': ['http://p'],
      },
    }], microformats2.from_as1(obj)['children'])

  def test_from_as1_reaction(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'content': ['✁'],
        'in-reply-to': ['https://orig/post'],
      },
    }, microformats2.from_as1({
      'objectType': 'activity',
      'verb': 'react',
      'content': '✁',
      'object': {'url': 'https://orig/post'},
    }))

  def test_from_as1_rsvp_maybe(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'in-reply-to': ['http://example.com/event'],
        'rsvp': ['maybe'],
      },
    }, microformats2.from_as1({
      'objectType': 'activity',
      'verb': 'rsvp-maybe',
      'object': {
        'id': 'http://example.com/event',
        'objectType': 'event',
      },
    }))

  def test_to_as1_rsvp_interested(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'rsvp-maybe',
      'object': {
        'id': 'http://example.com/event',
        'objectType': 'event',
      },
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'in-reply-to': ['http://example.com/event'],
        'rsvp': ['interested'],
      },
    }))

  def test_to_as1_rsvp_normalizes(self):
    for rsvp, verb in (
        (' Yes ', 'rsvp-yes'),
        ('NO', 'rsvp-no'),
        ('Interested\n', 'rsvp-maybe'),
    ):
      with self.subTest(rsvp=rsvp):
        self.assert_equals(verb, microformats2.to_as1({
          'type': ['h-entry'],
          'properties': {
            'in-reply-to': ['http://example.com/event'],
            'rsvp': [rsvp],
          },
        })['verb'])

  def test_json_to_html_only_url(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value="nostr:abc"></data>
<data class="p-name" value=""></data>
<a class="u-url" href="http://post">post</a>
<div class=""></div>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {
        'uid': ['nostr:abc'],
        'url': ['http://post'],
      },
    }))

  def test_json_to_html_rsvp_interested(self):
    self.assert_html_equals("""\
<article class="h-entry">
<data class="p-uid" value=""></data>
<span class="p-name"><data class="p-rsvp" value="interested">is interested.</data></span>
<div class="">
</div>
</article>
""", microformats2.json_to_html({
      'type': ['h-entry'],
      'properties': {'rsvp': ['interested']},
    }))

  def test_from_as1_multiple_object_urls(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'content': ['✁'],
        'in-reply-to': ['https://orig/post/1', 'https://orig/post/2'],
      },
    }, microformats2.from_as1({
      'objectType': 'activity',
      'verb': 'react',
      'content': '✁',
      'object': [
        {'url': 'https://orig/post/1'},
        {'url': 'https://orig/post/2'},
      ],
    }))

  def test_from_as1_proxy_links_arent_urls(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'content': ['hi'],
        'url': ['http://foo'],
      },
    }, microformats2.from_as1({
      'objectType': 'note',
      'content': 'hi',
      'urls': [
        'http://foo',
        {'value': 'at://did:plc:alice/app.bsky.feed.post/123', 'rel': 'canonical'},
        {
          'value': 'https://inst/note',
          'rel': 'alternate',
          'mimeType': 'application/activity+json',
        },
      ],
    }))

  def test_from_as1_not_dict(self):
    """This can happen if we get a dict instead of a list, e.g. with AS 2.0.

    Found via AS2 on http://evanminto.com/indieweb/activity-stream.php, e.g.:

    {
      "@context": "https://www.w3.org/ns/activitystreams",
      "0": {
        "name": "Evan reposted another post.",
        "type": "Announce",
        "actor": {
          "type": "Person",
          "name": "Evan Minto",
          "url": "http://evanminto.com"
        },
        "object": "http://www.harkavagrant.com/index.php?id=402"
      },
    ...
    """
    self.assert_equals({}, microformats2.from_as1('foo bar'))

  def test_from_as1_content_null(self):
    """https://console.cloud.google.com/errors/CNzPuIvvlbbd3QE"""
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'uid': ['tag:fake.com:10157']
      },
    }, microformats2.from_as1({
      'objectType': 'activity',
      'verb': 'react',
      'id': 'tag:fake.com:10157',
      'content': None,
    }))

  def test_from_as1_html_entities(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'content': ['foo " bar > > >']
      },
    }, microformats2.from_as1({
      'objectType': 'activity',
      'content': 'foo &quot; bar &gt; &#62; &#x3e;',
    }))

  def test_from_as1_string_id_replies_shares(self):
    self.assert_equals({
      'type': ['h-entry'],
    }, microformats2.from_as1({
      'objectType': 'note',
      'replies': 'http://foo',
      'shares': 'http://bar',
    }))

  def test_from_as1_iso8601_duration(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'video': ['http://vid/eo'],
        'duration': ['PT1M'],
      },
    }, microformats2.from_as1({
      'objectType': 'video',
      'stream': [{'url': 'http://vid/eo', 'duration': 'PT1M'}],
    }))

  def test_from_as1_int_duration(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'video': ['http://vid/eo'],
        'duration': ['P0DT90S'],
      },
    }, microformats2.from_as1({
      'objectType': 'video',
      'stream': [{'url': 'http://vid/eo', 'duration': 90}],
    }))

  def test_from_as1_prefers_own_stream_over_attachment_stream(self):
    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'video': ['http://obj/stream'],
        'audio': ['http://audio/stream'],
        'duration': ['P0DT90S'],
        'size': ['100'],
      },
    }, microformats2.from_as1({
      'objectType': 'note',
      'stream': [{'url': 'http://obj/stream', 'duration': 90, 'size': 100}],
      'attachments': [{
        'objectType': 'audio',
        'stream': [{'url': 'http://audio/stream', 'duration': 5, 'size': 5}],
      }],
    }))

  def test_get_string_urls(self):
    for expected, objs in (
        ([], []),
        (['asdf'], ['asdf']),
        ([], [{'type': 'h-ok'}]),
        ([], [{'properties': {'url': ['nope']}}]),
        ([], [{'type': ['h-ok'], 'properties': {'no': 'url'}}]),
        (['good1', 'good2'], ['good1',
                            {'type': ['h-ok']},
                            {'type': ['h-ok'], 'properties': {'url': ['good2']}}]),
        (['nested'], [{'type': ['h-ok'], 'properties': {'url': [
            {'type': ['h-nested'], 'url': ['nested']}]}}]),
        ):
      self.assertEqual(expected, microformats2.get_string_urls(objs))

  def test_json_to_html_no_properties_or_type(self):
    # just check that we don't crash
    microformats2.json_to_html({'x': 'y'})

  def test_tags_to_html_escapes_html(self):
    self.assert_equals(
      '<a class="tag" href="http://foo">&lt;bar&gt;</a>',
      microformats2.tags_to_html([{
        'url': 'http://foo',
        'displayName': '<bar>',
      }], 'tag'))

  def test_to_as1_with_location_hcard(self):
    obj = microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'location': [{
          'type': ['h-card'],
          'properties': {
            'name': ['Timeless Coffee Roasters'],
            'locality': ['Oakland'],
            'region': ['California'],
            'latitude': ['50.820641'],
            'longitude': ['-0.149522'],
            'url': ['https://kylewm.com/venues/timeless-coffee-roasters-oakland-california'],
          },
          'value': 'Timeless Coffee Roasters',
        }],
      }})
    self.assertEqual({
      'objectType': 'place',
      'latitude': 50.820641,
      'longitude': -0.149522,
      'position': '+50.820641-0.149522/',
      'displayName': 'Timeless Coffee Roasters',
      'url': 'https://kylewm.com/venues/timeless-coffee-roasters-oakland-california',
      'address': {
        'locality': 'Oakland',
        'region': 'California',
      },
    }, obj['location'])

  def test_to_as1_with_location_string(self):
    self.assert_equals({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
      },
    }, microformats2.to_as1({
      'type': ['h-event'],
      'properties': {
        'name': ['XYZ'],
        'location': ['the place'],
      },
    }))

  def test_to_as1_with_location_adr(self):
    self.assert_equals({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'address': {
          'streetAddress': '123 Main St',
          'locality': 'Springfield',
          'region': 'OR',
          'postalCode': '97477',
          'country': 'US',
        },
      },
    }, microformats2.to_as1({
      'type': ['h-event'],
      'properties': {
        'name': ['XYZ'],
        'location': [{
          'type': ['h-adr'],
          'properties': {
            'street-address': ['123 Main St'],
            'locality': ['Springfield'],
            'region': ['OR'],
            'postal-code': ['97477'],
            'country-name': ['US'],
          },
          'value': '123 Main St Springfield OR 97477 US',
        }],
      },
    }))

  def test_from_as1_location_address(self):
    event = {
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'address': {
          'streetAddress': '123 Main St',
          'locality': 'Springfield',
          'region': 'OR',
          'postalCode': '97477',
          'country': 'US',
        },
      },
    }
    self.assert_equals({
      'type': ['h-event'],
      'properties': {
        'name': ['XYZ'],
        'location': [{
          'type': ['h-card', 'p-location'],
          'properties': {
            'name': ['the place'],
            'street-address': ['123 Main St'],
            'locality': ['Springfield'],
            'region': ['OR'],
            'postal-code': ['97477'],
            'country-name': ['US'],
          },
        }],
      },
    }, microformats2.from_as1(event))

    self.assert_multiline_in("""\
<span class="p-location h-card">
<span class="p-name">the place</span>
<span class="p-street-address">123 Main St</span>
<span class="p-locality">Springfield</span>
<span class="p-region">OR</span>
<span class="p-postal-code">97477</span>
<span class="p-country-name">US</span>
</span>
""", microformats2.object_to_html(event), ignore_blanks=True)

  def test_to_as1_event_duration(self):
    for duration, start, end in (
        ('PT2H30M', '2017-07-12T17:30:00-07:00', '2017-07-12T20:00:00-07:00'),
        ('9000', '2017-07-12 17:30', '2017-07-12T20:00:00'),
        ('PT2H30M', 'not a time', None),
        ('xyz', '2017-07-12T17:30:00-07:00', None),
    ):
      with self.subTest(duration=duration, start=start):
        self.assert_equals(end, microformats2.to_as1({
          'type': ['h-event'],
          'properties': {
            'start': [start],
            'duration': [duration],
          },
        }).get('endTime'))

  def test_to_as1_event_duration_doesnt_override_end(self):
    self.assert_equals({
      'objectType': 'event',
      'startTime': '2017-07-12T17:30:00-07:00',
      'endTime': '2017-07-12T19:30:00-07:00',
    }, microformats2.to_as1({
      'type': ['h-event'],
      'properties': {
        'start': ['2017-07-12T17:30:00-07:00'],
        'end': ['2017-07-12T19:30:00-07:00'],
        'duration': ['PT5H'],
      },
    }))

  def test_to_as1_event_description(self):
    self.assert_equals({
      'objectType': 'event',
      'displayName': 'XYZ',
      'content': 'this event is gonna be great',
    }, microformats2.to_as1({
      'type': ['h-event'],
      'properties': {
        'name': ['XYZ'],
        'description': ['this event is gonna be great'],
      },
    }))

    self.assert_equals({
      'objectType': 'event',
      'content': 'the content',
    }, microformats2.to_as1({
      'type': ['h-event'],
      'properties': {
        'content': ['the content'],
        'description': ['the description'],
      },
    }))

  def test_to_as1_with_location_geo(self):
    self._test_to_as1_with_location({
      'location': [{
        'type': ['h-geo'],
        'properties': {
          'latitude': ['50.820641'],
          'longitude': ['-0.149522'],
        }
      }],
    })

  def test_to_as1_with_geo(self):
    self._test_to_as1_with_location({
      'geo': [{
        'properties': {
          'latitude': ['50.820641'],
          'longitude': ['-0.149522'],
        },
      }]
    })

  def test_to_as1_with_geo_url(self):
    self._test_to_as1_with_location({
      'geo': ['geo:50.820641,-0.149522;foo=bar'],
    })

  def test_to_as1_with_lat_lon_top_level(self):
    self._test_to_as1_with_location({
      'latitude': ['50.820641'],
      'longitude': ['-0.149522'],
    })

  def _test_to_as1_with_location(self, props):
    obj = microformats2.to_as1({
      'type': ['h-entry'],
      'properties': props,
    })
    self.assertEqual({
      'latitude': 50.820641,
      'longitude': -0.149522,
      'position': '+50.820641-0.149522/',
      'objectType': 'place',
    }, obj.get('location'))

  def test_to_as1_with_categories(self):
    obj = microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'category': [
          {
            'type': ['h-card'],
            'properties': {
              'name': ['Kyle Mahan'],
              'url': ['https://kylewm.com'],
            },
          },
          'cats',
          'indieweb']
      },
    })

    self.assertEqual([
      {
        'objectType': 'person',
        'displayName': 'Kyle Mahan',
        'url': 'https://kylewm.com',
      },
      {
        'objectType': 'hashtag',
        'displayName': 'cats',
      },
      {
        'objectType': 'hashtag',
        'displayName': 'indieweb',
      },
    ], obj.get('tags'))

  def test_to_as1_category_strips_hash(self):
    self.assertEqual({
      'objectType': 'note',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'foo',
      }],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'category': ['#foo'],
      },
    }))

  def test_to_as1_text_newlines(self):
    """Text newlines should not be converted to <br>s."""
    self.assert_equals({
      'objectType': 'note',
      'content': 'asdf\nqwer',
    }, microformats2.to_as1({
      'properties': {'content': [{'value': 'asdf\nqwer'}]},
    }))

  def test_to_as1_keeps_html_newlines(self):
    """HTML newlines should be preserved."""
    self.assert_equals({
      'objectType': 'note',
      'content': 'asdf\nqwer',
    }, microformats2.to_as1({
      'properties': {'content': [{'html': 'asdf\nqwer', 'value': ''}]},
    }))

  def test_to_as1_simple_url_author(self):
    """Simple URL-only authors should be handled ok."""
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo',
      'author': {
        'url': 'http://example.com',
        'objectType': 'person',
      },
    }, microformats2.to_as1({
      'properties': {
        'content': ['foo'],
        'author': ['http://example.com'],
      },
    }))

  def test_to_as1_simple_name_author(self):
    """Simple name-only authors should be handled ok."""
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo',
      'author': {
        'displayName': 'My Name',
        'objectType': 'person',
      },
    }, microformats2.to_as1({
      'properties': {
        'content': ['foo'],
        'author': ['My Name'],
      },
    }))

  @patch.object(util.session, 'get', return_value=requests_response("""
<div class="h-card">
<a class="p-name u-url" rel="me" href="/">Ms. ☕ Baz</a>
<img class="u-photo" src="/my/pic" alt="my pic" />
</div>
""", url='http://example.com',
    headers={'content-type': 'text/html; charset=utf-8'}))
  def test_to_as1_authorship_fetch_mf2_func(self, mock_get):
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo',
      'author': {
        'url': 'http://example.com/',
        'objectType': 'person',
        'displayName': 'Ms. ☕ Baz',
        'image': [{
          'url': 'http://example.com/my/pic',
          'displayName': 'my pic',
        }],
      },
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'content': ['foo'],
        'author': ['http://example.com'],
      },
    }, fetch_mf2=True))
    self.assertEqual('http://example.com', mock_get.call_args.args[0])

  def test_to_as1_embedded_responses(self):
    """Post with embedded responses as compound objects.

    https://martymcgui.re/2020/07/15/what-we-talk-about-when-were-talking-about-webmentions/
    """
    self.assert_equals({
      'objectType': 'activity',
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'like': [{
          'properties': {
            'url': ['https://foo/bar'],
          },
        }, {
          'properties': {
            'url': ['https://baz/biff'],
          },
        }],
        'rsvp': [{
          'properties': {},
        }],
      },
    }))

  def test_to_as1_rel_urls_actor_urls_text_title(self):
    """https://github.com/snarfed/bridgy-fed/issues/331"""
    self.assert_equals({
      'objectType': 'person',
      'url': 'http://one',
      'urls': [{
        'value': 'http://one',
      }, {
        'value': 'http://two',
        'displayName': 'two title',
      }, {
        'value': 'http://three',
      }, {
        'value': 'http://four',
        'displayName': 'four text',
      }],
    }, microformats2.to_as1({
      'type': ['h-card'],
      'properties': {
        'url': [
          'http://one',
          'http://two',
          'http://three',
          'http://four',
        ],
      },
    }, rel_urls={
      'http://one': {
        'rels': ['me'],
      },
      'http://two': {
        'title': 'two title ',
      },
      'http://four': {
        'title': 'four title ',
        'text': ' four text',
      },
    }))

  def test_to_as1_rel_urls_actor_urls_text_title_one_url(self):
    """https://github.com/snarfed/bridgy-fed/issues/331"""
    self.assert_equals({
      'objectType': 'person',
      'url': 'http://one',
      'urls': [{
        'value': 'http://one',
        'displayName': 'one text',
      }],
    }, microformats2.to_as1({
      'type': ['h-card'],
      'properties': {
        'url': ['http://one'],
      },
    }, rel_urls={
      'http://one': {
        'rels': ['me'],
        'text': ' one text\n ',
      },
    }))

  def test_to_as1_rel_urls_proxy_links(self):
    self.assert_equals({
      'objectType': 'note',
      'url': 'http://post',
      'urls': [{
        'value': 'http://post',
      }, {
        'value': 'http://inst/note',
        'rel': 'alternate',
        'mimeType': 'application/activity+json',
      }, {
        'value': 'at://did:plc:123/app.bsky.feed.post/456',
        'rel': 'canonical',
      }, {
        'value': 'nostr:nevent123',
        'rel': 'alternate',
      }],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'url': ['http://post'],
      },
    }, rel_urls={
      'http://inst/note': {
        'rels': ['alternate'],
        'type': 'application/activity+json',
      },
      'at://did:plc:123/app.bsky.feed.post/456': {
        'rels': ['canonical'],
      },
      'nostr:nevent123': {
        'rels': ['alternate'],
      },
      # not proxy links
      'http://post/feed.xml': {
        'rels': ['alternate'],
        'type': 'application/rss+xml',
      },
      'http://other/post': {
        'rels': ['canonical'],
      },
      'http://post/schema.jsonld': {
        'rels': ['alternate'],
        'type': 'application/ld+json',
      },
      'at://did:plc:123': {
        'rels': ['me'],
      },
      'http://inst/other': {
        'rels': ['webmention'],
        'type': 'application/activity+json',
      },
    }))

  def test_to_as1_rel_urls_proxy_link_no_u_url(self):
    self.assert_equals({
      'objectType': 'note',
      'urls': [{
        'value': 'at://did:plc:123/app.bsky.feed.post/456',
        'rel': 'canonical',
      }],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {},
    }, rel_urls={
      'at://did:plc:123/app.bsky.feed.post/456': {
        'rels': ['canonical'],
      },
    }))

  def test_to_as1_bad_timestamps(self):
    for bad in ('*', '1735561920000', 'foo'):
      self.assert_equals({
        'objectType': 'note',
        'published': bad,
      }, microformats2.to_as1({
        'type': ['h-entry'],
        'properties': {
          'published': [bad],
        },
      }))

  def test_to_as1_bookmark_hcite(self):
    # github.com/snarfed/granary/issues/918
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'bookmark',
        'targetUrl': 'http://book/marked',
      },
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'bookmark-of': [{
          'type': ['h-cite'],
          'properties': {
            'name': ['a title'],
            'url': ['http://book/marked']
          },
          'value': 'http://book/marked',
        }]
      },
    }))

  def test_hfeed_to_as1(self):
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'content': 'foo',
        'content_is_html': True,
      },
    }, {
      'objectType': 'activity',
      'verb': 'share',
      'object': 'http://orig/post',
      'content_is_html': True,
    }], microformats2.hfeed_to_as1({
      'items': [{
        'type': ['h-entry'],
        'properties': {
          'content': ['foo'],
        },
      }, {
        'type': ['h-entry'],
        'properties': {
          'repost-of': ['http://orig/post'],
        },
      }],
    }))

  def test_hfeed_to_as1_implied_false(self):
    parsed = {
      'items': [{
        'type': ['h-entry'],
        'properties': {
          'content': ['foo'],
        },
      }],
    }
    self.assert_equals([], microformats2.hfeed_to_as1(parsed, implied=False))

    parsed['items'].append({
      'type': ['h-feed'],
      'children': [{
        'type': ['h-entry'],
        'properties': {
          'content': ['bar'],
        },
      }],
    })
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'content': 'bar',
        'content_is_html': True,
      },
    }], microformats2.hfeed_to_as1(parsed, implied=False))

  def test_html_hfeed_to_as1_implied_false(self):
    self.assert_equals([], microformats2.html_hfeed_to_as1("""\
<article class="h-entry">
<div class="e-content">foo</div>
</article>""", implied=False))

  def test_find_author(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'my name',
      'image': [{'url': 'http://pic/ture'}],
      }, microformats2.find_author(mf2py.parse(doc="""\
<body class="h-entry">
<div class="p-author h-card">
<a class="p-name" href="http://li/nk">my name</a>
<img class="u-photo" src="http://pic/ture" />
</div>
</body>
""", url='http://123')))

  def test_hcard_to_html_no_properties(self):
    self.assertEqual('', microformats2.hcard_to_html({}))
    self.assertEqual('', microformats2.hcard_to_html({'properties': {}}))

  def test_hcard_to_html_only_id(self):
    self.assert_html_equals("""\
<span class="">
  <data class="p-uid" value="https://foo/bar"></data>
  <a class="u-url" href="https://foo/bar">foo/bar</a>
</span>
""", microformats2.hcard_to_html({
  'properties': {
    'uid': ['https://foo/bar'],
  },
}))

  def test_share_activity_to_json_html(self):
    """Should translate the full activity, not just the object."""
    share = {
      'verb': 'share',
      'actor': {'displayName': 'sharer'},
      'object': {
        'content': 'original',
        'actor': {'displayName': 'author'},
      },
    }

    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'author': [{
          'type': ['h-card'],
          'properties': {'name': ['sharer']},
        }],
        'repost-of': [{
          'type': ['h-cite'],
          'properties': {
            'content': ['original'],
            'author': [{
              'type': ['h-card'],
              'properties': {'name': ['author']},
            }],
          }
        }],
      },
    }, microformats2.activity_to_json(share, synthesize_content=False))

    self.assert_multiline_in("""\
Shared a post by <span class="h-card">
<span class="p-name">author</span>
""", microformats2.activities_to_html([share]), ignore_blanks=True)

  def test_activities_to_html_like(self):
    self.assert_html_equals("""\
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body class="">
<article class="h-entry">
  <data class="p-uid" value="http://localhost:3000/users/ryan#likes/7"></data>
  <span class="p-author h-card">
    <a class="u-url" href="http://localhost:3000/users/ryan">localhost:3000/users/ryan</a>
  </span>
  <div class="e-content">
  <a href="http://localhost/2017-10-01_mastodon-dev-6">likes this.</a>
  </div>
<a class="u-like-of" href="http://localhost/2017-10-01_mastodon-dev-6"></a>
</article>
</body>
</html>
""", microformats2.activities_to_html([{
  'id': 'http://localhost:3000/users/ryan#likes/7',
  'objectType': 'activity',
  'verb': 'like',
  'object': {'url': 'http://localhost/2017-10-01_mastodon-dev-6'},
  'actor': {'url': 'http://localhost:3000/users/ryan'},
}]))

  def test_html_hfeed_to_as1_brs_to_newlines(self):
    """Mostly tests that mf2py converts <br>s to \ns.

    Background:
    https://github.com/snarfed/granary/issues/142
    https://github.com/microformats/mf2py/issues/51
    https://pin13.net/mf2/whitespace.html
    """
    html = """\
<article class="h-entry">
<div class="e-content p-name">foo bar<br />baz <br><br> baj</div>
</article>"""
    activities = microformats2.html_hfeed_to_as1(html)
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'content': 'foo bar<br/>baz <br/><br/> baj',
        'content_is_html': True,
        'displayName': 'foo bar\nbaz \n\n baj',
      },
    }], activities)

  def test_html_hfeed_to_as1_filters_items(self):
    """Check that we omit h-cards inside h-feeds."""
    self.assert_equals([], microformats2.html_hfeed_to_as1("""\
<div class="h-feed">
  <article class="h-card">
    <a href="http://foo">bar</a>
  </article>
</div>"""))

  def test_size_to_bytes(self):
    for input, expected in (
        (None, None),
        ('', None),
        (123, 123),
        ('123', 123),
        ('  123\n  ', 123),
        ('1.23 KB', 1230),
        ('5 MB', 5000000),
    ):
      self.assertEqual(expected, microformats2.size_to_bytes(input), input)

  def test_normalize_timestamps(self):
    bad = ['2023-01-01', '2023-08-11 15:32-0700']
    good = ['2023-01-01T00:00:00', '2023-08-11T15:32:00-07:00']

    for input, expected in zip(bad, good):
      self.assertEqual(expected, microformats2.maybe_normalize_iso8601(input))

    self.assert_equals({
      'objectType': 'note',
      'published': good[0],
      'updated': good[1],
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'published': [bad[0]],
        'updated': [bad[1]],
      },
    }))

    self.assert_equals({
      'type': ['h-entry'],
      'properties': {
        'published': [good[0]],
        'updated': [good[1]],
      },
    }, microformats2.from_as1({
      'objectType': 'note',
      'published': bad[0],
      'updated': bad[1],
    }))

  def test_normalize_timestamp_composite_object(self):
    self.assert_equals({
      'objectType': 'note',
      'published': '2020-02-21T12:00:00',
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'published': [{
          'type': ['h-entry'],
          'properties': {
            'name': ['21'],
          },
          'value': '2020-02-21 12:00:00',
        }],
      },
    }))

  def test_bad_location(self):
    self.assert_equals({
      'objectType': 'note',
    }, microformats2.to_as1({
      'type': ['h-entry'],
      'properties': {
        'location': [
          ['h-geo'],
        ],
      },
    }))

  def test_get_title(self):
    self.assert_equals('my title', microformats2.get_title({
      'items': [{
        'type': ['h-feed'],
        'properties': {
          'name': ['my title'],
        },
      }],
    }))

  def test_get_title_no_name(self):
    self.assert_equals('', microformats2.get_title({
      'items': [{
        'type': ['h-feed'],
        'properties': {},
      }],
    }))

  def test_get_title_name_is_hcard(self):
    self.assert_equals('name value', microformats2.get_title({
      'items': [{
        'type': ['h-feed'],
        'properties': {
          'name': [{
            "type": ["h-card"],
            "properties": {
              "name": ["inner name"]
            },
            "value": "name value",
          }],
        },
      }],
    }))
