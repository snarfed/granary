"""Unit tests for atom.py."""
import copy
from unittest.mock import patch
from xml.etree import ElementTree

import requests
from webutil import testutil, util
from webutil.testutil import requests_response

from .. import atom
from . import test_facebook
from . import test_instagram
from . import test_twitter

INSTAGRAM_ENTRY_BODY = """\
<author>
 <activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
 <uri>https://www.instagram.com/snarfed/</uri>
 <name>Ryan B</name>
</author>

  <activity:object-type>http://activitystrea.ms/schema/1.0/photo</activity:object-type>
  <id>tag:instagram.com:123_456</id>
  <title>this picture -&gt; is #abc @foo #xyz</title>
  <content type="html"><![CDATA[
this picture -&gt; is #abc <a href="https://www.instagram.com/foo/">@foo</a> #xyz
<p>
<a class="link" href="https://www.instagram.com/p/ABC123/">
<img class="u-photo" src="http://attach/image/big" alt="" />
</a>
</p>
<p><span class="p-location h-card">
  <data class="p-uid" value="tag:instagram.com:520640"></data>
  <a class="p-name u-url" href="https://instagram.com/explore/locations/520640/">Le Truc</a>
</span></p>
  ]]></content>

  <link rel="alternate" type="text/html" href="https://www.instagram.com/p/ABC123/" />
  <link rel="ostatus:conversation" href="https://www.instagram.com/p/ABC123/" />
    <link rel="ostatus:attention" href="https://www.instagram.com/snarfed/" />
    <link rel="mentioned" href="https://www.instagram.com/snarfed/" />
  <category term="abc" />
  <category term="xyz" />
  <link rel="ostatus:attention" href="https://www.instagram.com/foo/" />
  <link rel="mentioned" href="https://www.instagram.com/foo/" />
  <activity:verb>http://activitystrea.ms/schema/1.0/post</activity:verb>
  <published>2012-09-22T05:25:42+00:00</published>
  <updated>2012-09-22T05:25:42+00:00</updated>
  <georss:point>37.3 -122.5</georss:point>
  <georss:featureName>Le Truc</georss:featureName>
  <link rel="self" href="https://www.instagram.com/p/ABC123/" />
<link rel="enclosure" href="http://attach/image/big" type="" />"""
INSTAGRAM_ENTRY = """\
<?xml version="1.0" encoding="UTF-8"?>
<entry xml:lang="en-US"
       xmlns="http://www.w3.org/2005/Atom"
       xmlns:activity="http://activitystrea.ms/spec/1.0/"
       xmlns:georss="http://www.georss.org/georss"
       xmlns:ostatus="http://ostatus.org/schema/1.0"
       xmlns:thr="http://purl.org/syndication/thread/1.0"
       >
""" + INSTAGRAM_ENTRY_BODY + """
</entry>
"""
INSTAGRAM_FEED = """\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US"
       xmlns="http://www.w3.org/2005/Atom"
       xmlns:activity="http://activitystrea.ms/spec/1.0/"
       xmlns:georss="http://www.georss.org/georss"
       xmlns:ostatus="http://ostatus.org/schema/1.0"
       xmlns:thr="http://purl.org/syndication/thread/1.0"
       >
<entry>
""" + INSTAGRAM_ENTRY_BODY + """
</entry>
</feed>
"""
INSTAGRAM_ACTIVITY = {
  'objectType': 'activity',
  'verb': 'post',
  'id': 'tag:instagram.com:123_456',
  'url': 'https://www.instagram.com/p/ABC123/',
  'actor': {
    'displayName': 'Ryan B',
    'objectType': 'person',
    'url': 'https://www.instagram.com/snarfed/',
  },
  'title': 'this picture -> is #abc @foo #xyz',
  'object': {
    'objectType': 'photo',
    'id': 'tag:instagram.com:123_456',
    'url': 'https://www.instagram.com/p/ABC123/',
    'author': {
      'displayName': 'Ryan B',
      'objectType': 'person',
      'url': 'https://www.instagram.com/snarfed/',
    },
    'displayName': 'this picture -> is #abc @foo #xyz',
    'content': 'this picture -&gt; is #abc <a href="https://www.instagram.com/foo/">@foo</a> #xyz <p> <a class="link" href="https://www.instagram.com/p/ABC123/"> <img class="u-photo" src="http://attach/image/big" alt="" /> </a> </p> <p><span class="p-location h-card"> <data class="p-uid" value="tag:instagram.com:520640"></data> <a class="p-name u-url" href="https://instagram.com/explore/locations/520640/">Le Truc</a> </span></p>',
    'published': '2012-09-22T05:25:42+00:00',
    'updated': '2012-09-22T05:25:42+00:00',
    'tags': [{
      'objectType': 'hashtag',
      'displayName': 'abc',
    }, {
      'objectType': 'hashtag',
      'displayName': 'xyz',
    }, {
      'objectType': 'mention',
      'url': 'https://www.instagram.com/foo/',
      'displayName': '@foo',
    }, {
      'objectType': 'link',
      'url': 'https://instagram.com/explore/locations/520640/',
      'displayName': 'Le Truc',
    }],
    'location': {
      'displayName': 'Le Truc',
      'latitude': 37.3,
      'longitude': -122.5,
      'position': '+37.300000-122.500000/',
    },
  },
}


class AtomTest(testutil.TestCase):

  def test_from_as1(self):
    for test_module in test_facebook, test_instagram, test_twitter:
      with self.subTest(test_module):
        request_url = 'http://request/url?access_token=foo'
        host_url = 'http://host/url'
        base_url = 'http://base/url'
        self.assert_multiline_equals(
          test_module.ATOM % {
            'request_url': request_url,
            'host_url': host_url,
            'base_url': base_url,
          },
          atom.from_as1(
            [copy.deepcopy(test_module.ACTIVITY)],
            test_module.ACTOR,
            request_url=request_url,
            host_url=host_url,
            xml_base=base_url
          ),
          ignore_blanks=True)

  def test_from_as1_entry(self):
    self.assert_multiline_equals(
      INSTAGRAM_ENTRY,
      atom.from_as1(copy.deepcopy(test_instagram.ACTIVITY)),
      ignore_blanks=True)

  def test_atom_to_activity(self):
    self.assert_equals(INSTAGRAM_ACTIVITY, atom.atom_to_activity(INSTAGRAM_ENTRY))

  def test_to_as1_feed(self):
    self.assert_equals([INSTAGRAM_ACTIVITY], atom.to_as1(INSTAGRAM_FEED))

  def test_to_as1_entry(self):
    self.assert_equals([INSTAGRAM_ACTIVITY], atom.to_as1(INSTAGRAM_ENTRY))

  def test_to_as1_categories(self):
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'tags': [{
          'objectType': 'hashtag',
          'displayName': 'foo',
        }, {
          'objectType': 'hashtag',
          'displayName': 'Bar Baz',
        }],
      },
    }], atom.to_as1("""<?xml version="1.0" encoding="UTF-8"?>
<entry xmlns="http://www.w3.org/2005/Atom">
  <category term="foo" />
  <category term="bar" scheme="http://tags/" label="Bar Baz" />
  <category />
</entry>
"""))

  def test_to_as1_enclosures(self):
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'attachments': [{
          'objectType': 'audio',
          'stream': {'url': 'http://a/podcast.mp3', 'size': 123},
        }, {
          # no type attribute: guessed from the href extension
          'objectType': 'video',
          'stream': {'url': 'http://a/vidjo.mov'},
        }, {
          # bad length: kept, without a size
          'objectType': 'audio',
          'stream': {'url': 'http://a/bad-length.mp3'},
        }],
        'image': [{
          'url': 'http://a/pic.jpg',
          'mimeType': 'image/jpeg',
          'size': 456,
        }],
      },
    }], atom.to_as1("""<?xml version="1.0" encoding="UTF-8"?>
<entry xmlns="http://www.w3.org/2005/Atom">
  <link rel="enclosure" href="http://a/podcast.mp3" type="audio/mpeg" length="123" />
  <link rel="enclosure" href="http://a/vidjo.mov" />
  <link rel="enclosure" href="http://a/pic.jpg" type="image/jpeg" length="456" />
  <link rel="enclosure" href="http://a/doc.pdf" type="application/pdf" />
  <link rel="enclosure" type="audio/mpeg" />
  <link rel="enclosure" href="http://a/bad-length.mp3" type="audio/mpeg" length="²" />
  <link rel="enclosure" href="http://[bad/x.mp3" />
  <link rel="enclosure" href="http://[bad/y.mp3" type="audio/mpeg" />
</entry>
"""))

  def test_to_as1_like(self):
    for atom_obj, as_obj in (
        ('foo', {'objectType': 'note', 'id': 'foo', 'url': 'foo'}),
        ('<id>foo</id>', {'objectType': 'note', 'id': 'foo'}),
        ('<uri>foo</uri>', {'objectType': 'note', 'id': 'foo', 'url': 'foo'}),
      ):
      self.assert_equals([{
        'url': 'like-url',
        'objectType': 'activity',
        'verb': 'like',
        'object': as_obj,
      }], atom.to_as1(f"""<?xml version="1.0" encoding="UTF-8"?>
<entry xmlns="http://www.w3.org/2005/Atom"
       xmlns:activity="http://activitystrea.ms/spec/1.0/">
  <link rel="alternate" type="text/html" href="like-url" />
  <activity:verb>http://activitystrea.ms/schema/1.0/like</activity:verb>
  <activity:object>{atom_obj}</activity:object>
</entry>
"""))

  def test_from_as1_like(self):
    for obj in {'id': 'foo', 'url': 'foo'}, {'id': 'foo'}, {'url': 'foo'}:
      self.assert_multiline_in("""\
<activity:verb>http://activitystrea.ms/schema/1.0/like</activity:verb>
<activity:object>foo</activity:object>
<published>2012-02-22</published>
<updated>2013-10-25</updated>
""", atom.from_as1({
        'url': 'like-url',
        'objectType': 'activity',
        'verb': 'like',
        'object': obj,
        'published': '2012-02-22',
        'updated': '2013-10-25',
      }), ignore_blanks=True)

  def test_from_as1_bookmark(self):
    got = atom.from_as1({
      'url': 'bookmark-url',
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'bookmark',
        'targetUrl': 'http://orig',
      },
      'published': '2012-02-22',
      'updated': '2013-10-25',
    })
    self.assert_multiline_in("""\
<activity:object-type>http://activitystrea.ms/schema/1.0/bookmark</activity:object-type>
""", got, ignore_blanks=True)
    self.assert_multiline_in("""\
<activity:verb>http://activitystrea.ms/schema/1.0/post</activity:verb>
<published>2012-02-22</published>
<updated>2013-10-25</updated>
<link rel="self" href="bookmark-url" />
""", got, ignore_blanks=True)

  def test_from_as1_author_without_properties(self):
    """https://console.cloud.google.com/errors/CMPawqSghuDquwE"""
    self.assertIn('<title>foo</title>', atom.from_as1({
      'object': {
        'displayName': 'foo',
        'attachments': [{
          'objectType': 'article',
          'author': {
            'objectType': 'person'
          },
        }],
      }}))

  def test_to_as1_reply(self):
    expected = {
      'objectType': 'activity',
      'verb': 'post',
      'id': 'reply-url',
      'url': 'reply-url',
      'inReplyTo': [{'id': 'foo-id', 'url': 'foo-url'}],
      'object': {
        'objectType': 'note',
        'id': 'reply-url',
        'url': 'reply-url',
        'content': 'I hereby ☕ reply.',
        'inReplyTo': [{'id': 'foo-id', 'url': 'foo-url'}],
      },
    }
    self.assert_equals([expected], atom.to_as1("""\
<?xml version="1.0" encoding="UTF-8"?>
<entry xmlns="http://www.w3.org/2005/Atom"
       xmlns:thr="http://purl.org/syndication/thread/1.0">
  <uri>reply-url</uri>
  <thr:in-reply-to ref="foo-id" href="foo-url" />
  <content>I hereby ☕ reply.</content>
</entry>
"""))

  def test_to_as1_in_reply_to_text(self):
    expected = {
      'objectType': 'activity',
      'verb': 'post',
      'inReplyTo': [{'id': 'my-inreplyto', 'url': 'my-inreplyto'}],
      'object': {
        'objectType': 'note',
        'inReplyTo': [{'id': 'my-inreplyto', 'url': 'my-inreplyto'}],
      },
    }
    self.assert_equals([expected], atom.to_as1("""\
<?xml version="1.0" encoding="UTF-8"?>
<entry xmlns:thr="http://purl.org/syndication/thread/1.0">
  <thr:in-reply-to>my-inreplyto</thr:in-reply-to>
</entry>
"""))

  def test_to_as1_unicode_title(self):
    """Unicode smart quote in the <title> element."""
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'title': 'How quill’s editor looks',
      'object': {
        'objectType': 'article',
        'displayName': 'How quill’s editor looks',
      },
    }], atom.to_as1("""\
<?xml version='1.0' encoding='UTF-8'?>
<entry xmlns='http://www.w3.org/2005/Atom'>
  <title>How quill’s editor looks</title>
</entry>
"""))

  def test_to_as1_object_type_without_title(self):
    for title, object_type, expected in (
        ('', 'photo', 'photo'),
        ('<title>hi</title>', 'photo', 'photo'),
        ('', None, 'note'),
        ('<title>hi</title>', None, 'article'),
      ):
      type_elem = ''
      if object_type:
        type_elem = ('<activity:object-type>'
                     f'http://activitystrea.ms/schema/1.0/{object_type}'
                     '</activity:object-type>')
      got = atom.to_as1(f"""\
<entry xmlns="http://www.w3.org/2005/Atom"
       xmlns:activity="http://activitystrea.ms/spec/1.0/">
  {title}
  {type_elem}
</entry>
""")
      self.assertEqual(expected, got[0]['object']['objectType'],
                       (title, object_type))

  def test_to_as1_georss_point_extra_whitespace(self):
    # GeoRSS Simple allows any whitespace between lat and long
    for point in '37.3  -122.5', '37.3\n    -122.5', '37.3\t-122.5':
      got = atom.to_as1(f"""\
<entry xmlns="http://www.w3.org/2005/Atom"
       xmlns:georss="http://www.georss.org/georss">
  <georss:point>{point}</georss:point>
</entry>
""")
      location = got[0]['object']['location']
      self.assertEqual(37.3, location['latitude'], repr(point))
      self.assertEqual(-122.5, location['longitude'], repr(point))

  def test_atom_to_object_uri(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'http://post',
      'url': 'http://post',
    }, atom.to_as1("""\
<entry xmlns="http://www.w3.org/2005/Atom">
  <uri>http://post</uri>
</entry>
""")[0]['object'])

  def test_atom_to_object_link_self(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'http://post',
      'url': 'http://post',
    }, atom.to_as1("""\
<entry xmlns="http://www.w3.org/2005/Atom">
  <link rel="self" href="http://post" />
</entry>
""")[0]['object'])

  def test_atom_to_object_link_no_rel(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'hatenablog://entry/6801883189071989588',
      'url': 'https://foobar.hatenablog.com/entry/2024/01/05',
    }, atom.to_as1("""\
<entry xmlns="http://www.w3.org/2005/Atom" xml:lang="ja">
  <link href="https://foobar.hatenablog.com/entry/2024/01/05"/>
  <id>hatenablog://entry/6801883189071989588</id>
</entry>
""")[0]['object'])

  def test_atom_to_object_link_alternate(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'http://post',
      'url': 'http://post',
    }, atom.to_as1("""\
<entry xmlns="http://www.w3.org/2005/Atom">
  <link rel="alternate" type="text/html" href="http://post" />
</entry>
""")[0]['object'])

  def test_to_as1_use_feed_author_id_url(self):
    expected_author = {
      'id': 'id:ryan',
      'url': 'http://ryan',
      'displayName': 'Ryan B',
    }
    self.assert_equals([{
      'objectType': 'activity',
      'verb': 'post',
      'id': 'http://post',
      'url': 'http://post',
      'actor': expected_author,
      'object': {
        'objectType': 'note',
        'id': 'http://post',
        'url': 'http://post',
        'author': expected_author,
        'url': 'http://post',
        'content': 'foo',
      },
    }], atom.to_as1(f"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US" xmlns="http://www.w3.org/2005/Atom">
<author>
  <id>id:ryan</id>
  <uri>http://ryan</uri>
</author>
<entry>
  <uri>http://post</uri>
  <content>foo</content>
  <author>
    <name>Ryan B</name>
  </author>
</entry>
</feed>
"""))

  def test_title(self):
    self.assert_multiline_in(
      '\n<title>my title</title>',
      atom.from_as1([copy.deepcopy(test_facebook.ACTIVITY)],
                    test_facebook.ACTOR, title='my title'))

  def test_strip_html_tags_from_titles(self):
    activity = copy.deepcopy(test_facebook.ACTIVITY)
    activity['content'] = '<p>foo &amp; <a href="http://bar">bar</a></p>'
    self.assert_multiline_in(
      '<title>foo &amp; bar</title>\n',
      atom.from_as1([activity], {}))

    # ellipsize in the middle of an HTML tag. (ellipsize defaults to 14 words)
    del activity['displayName']
    activity['content'] = '<p>I’ve been looking over Mike Hoerger’s <a href="https://www.pmc19.com/data/index.php">Pandemic Mitigation Collaborative - Data Tracker</a> which estimates and projects...</p>'
    self.assert_multiline_in(
      '<title>I’ve been looking over Mike Hoerger’s Pandemic Mitigation Collaborative - Data Tracker which estimates...</title>\n',
      atom.from_as1([activity], {}))

  def test_content_cdata_end_doesnt_break_out(self):
    evil = ']]><x:script xmlns:x="http://www.w3.org/1999/xhtml">alert(1)</x:script><![CDATA['
    got = atom.activities_to_atom([{
      'objectType': 'note',
      'content': f'<p>foo{evil}</p>',
      'attachments': [{'objectType': 'note', 'content': f'bar{evil}'}],
    }], {})

    root = ElementTree.fromstring(got)
    self.assertEqual([], [elem.tag for elem in root.iter() if 'xhtml' in elem.tag])
    content = root.find('{http://www.w3.org/2005/Atom}entry/{http://www.w3.org/2005/Atom}content').text
    self.assertIn(f'foo{evil}', content)
    self.assertIn('bar]]&gt;alert(1)', content)

  def test_render_content_as_html(self):
    self.assert_multiline_in(
      '<a href="https://twitter.com/foo">@twitter</a> meets @seepicturely at <a href="https://twitter.com/search?q=%23tcdisrupt">#tcdisrupt</a> &lt;3 <a href="http://first/link/">first</a> <a href="http://instagr.am/p/MuW67/">instagr.am/p/MuW67</a> ',
      atom.from_as1([copy.deepcopy(test_twitter.ACTIVITY)], test_twitter.ACTOR,
                    title='my title'))

  def test_categories(self):
    activity = copy.deepcopy(test_instagram.ACTIVITY)
    activity['object']['tags'] = [
      {'objectType': 'hashtag', 'displayName': 'foo'},
      {'displayName': 'bar'},
      {'objectType': 'person', 'displayName': 'someone', 'url': 'http://someone/'},
      {'verb': 'like', 'displayName': 'liked'},
    ]
    for t in activity['object']['tags']:
      t['object_type'] = repr(t.get('objectType'))

    out = atom.from_as1([activity], test_instagram.ACTOR)
    self.assert_multiline_in('<category term="foo" />', out)
    self.assert_multiline_in('<category term="bar" />', out)
    self.assertNotIn('<category term="someone"', out)
    self.assertNotIn('<category term="liked"', out)

  def test_render_with_images(self):
    """Attached images are rendered inline as HTML."""
    activity = copy.deepcopy(test_instagram.ACTIVITY)
    activity['object']['attachments'].append(
      {'objectType': 'image', 'image': {'url': 'http://image/2'}})

    got = atom.from_as1([activity],test_instagram.ACTOR, title='')
    self.assert_multiline_in(
      '<img class="u-photo" src="http://attach/image/big"', got)
    self.assert_multiline_in(
      '<img class="u-photo" src="http://image/2"', got)

  def test_render_untitled_image(self):
    """Images should be included even if there is no other content
    """
    activity = copy.deepcopy(test_instagram.ACTIVITY)
    del activity['object']['content']
    self.assert_multiline_in(
      '<img class="u-photo" src="http://attach/image/big"',
      atom.from_as1([activity], test_instagram.ACTOR, title='my title'))

  def test_render_image_without_url(self):
    activity = copy.deepcopy(test_instagram.ACTIVITY)
    activity['object']['attachments'].append(
      {'objectType': 'image', 'image': {'href': 'http://image/2'}})

    # just check that we don't crash
    atom.from_as1([activity], test_instagram.ACTOR)

  def test_render_share(self):
    activity = {
      'verb': 'share',
      'content': "sharer's comment",
      'object': {
        'content': 'original object',
        'author': {'displayName': 'Mr. Foo'},
      },
    }

    out = atom.from_as1([activity], {})
    self.assert_multiline_in("""
<title>sharer&#39;s comment</title>
""", out)
    self.assert_multiline_in("""
sharer's comment
""", out)
    self.assertNotIn('original object', out)

  def test_render_share_no_content(self):
    activity = {
      'verb': 'share',
      'object': {
        'content': 'original object',
        'author': {'displayName': 'Mr. Foo'},
      },
    }

    out = atom.from_as1([activity], {})
    self.assert_multiline_in("""
Shared a post by <span class="h-card">
<span class="p-name">Mr. Foo</span>
</span>
original object
""", out)

  def test_render_share_of_obj_with_attachments(self):
    """This is e.g. a retweet of a quote tweet."""
    activity = {
      'verb': 'share',
      'object': {
        'content': 'RT @quoter: comment',
        'attachments': [{
          'objectType': 'note',
          'content': 'quoted text',
        }, {
          'objectType': 'video',
          'stream': [{'url': 'http://a/vidjo/1.mov'}],
        }],
      },
    }

    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assertIn('RT @quoter: comment', out)
    self.assert_multiline_in("""\
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
quoted text
</div>
</article>
</blockquote>
""", out, ignore_blanks=True)
    self.assert_multiline_in("""
<p>
<video class="u-video" src="http://a/vidjo/1.mov" controls="controls" poster="">Your browser does not support the video tag. <a href="http://a/vidjo/1.mov">Click here to view directly. </a></video>
</p>""", out)

  def test_render_event_omits_object_type_verb(self):
    activity = {'object': {'content': 'X <y> http://z?w a&b c&amp;d e&gt;f'}}

    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assert_multiline_in('X <y> http://z?w a&amp;b c&amp;d e&gt;f', out)
    self.assertNotIn('a&b', out)

  def test_render_encodes_ampersands(self):
    activity = {
      'object': {
        # only the one unencoded & in a&b should be encoded
        'content': 'X <y> http://z?w a&b c&amp;d e&gt;f',
        'author': {
          'displayName': 'Alice & Bob',
          'url': 'http://alice/?and&bob',
        },
      },
    }

    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assert_multiline_in('X <y> http://z?w a&amp;b c&amp;d e&gt;f', out)
    self.assertNotIn('a&b', out)
    self.assertNotIn('and&bob', out)

  def test_render_encodes_ampersands_in_quote_tweets(self):
    activity = {'object': {
      'content': 'outer',
      'attachments': [{
        'objectType': 'note',
        'content': 'X <y> http://z?w a&b c&amp;d e&gt;f',
      }],
    }}

    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assert_multiline_in('X  http://z?w a&amp;b c&amp;d e&gt;f', out)
    self.assertNotIn('a&b', out)

  def test_render_missing_object_type_and_verb(self):
    activity = {'object': {'content': 'foo'}}
    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assertNotIn('>http://activitystrea.ms/schema/1.0/<', out)

  def test_updated_defaults_to_published(self):
    activities = [
      {'object': {'published': '2013-12-27T17:25:55+02:00'}},
      {'object': {'published': '2014-12-27 17:25:55-0800'}},
      {'object': {'published': '2015-12-27 17:25:55'}},
    ]

    out = atom.from_as1(activities, test_twitter.ACTOR, title='my title')
    self.assert_multiline_in('<updated>2013-12-27T17:25:55+02:00</updated>', out)
    self.assert_multiline_in('<updated>2014-12-27T17:25:55-08:00</updated>', out)
    self.assert_multiline_in('<updated>2015-12-27T17:25:55Z</updated>', out)

  def test_escape_urls(self):
    url = 'http://foo/bar?baz&baj'
    activity = {'url': url, 'object': {}}

    out = atom.from_as1([activity], test_twitter.ACTOR, title='my title')
    self.assert_multiline_in('<id>http://foo/bar?baz&amp;baj</id>', out)
    self.assertNotIn(url, out)

  def test_object_only(self):
    out = atom.from_as1([{'object': {
      'displayName': 'Something',
      'id': 'http://x/y',
      'author': {
        'image': {'url': 'http://voxpelli.com/avatar.jpg'},
        'url': 'http://x/',
      },
      'url': 'http://x/y',
    }}], test_twitter.ACTOR)

    for expected in (
        '<link rel="alternate" type="text/html" href="http://x/y" />',
        '<link rel="self" href="http://x/y" />',
        '<uri>http://x/</uri>',
        ):
      self.assert_multiline_in(expected, out)

  def test_empty_object_and_content(self):
    out = atom.from_as1([{
      'object': None,
      'content': 'fooey barry',
    }], None)
    self.assert_multiline_in('fooey barry', out)

  def test_from_as1_no_url_rel_self_link_fallback_to_id(self):
    out = atom.from_as1([{
      'id': 'http://x/y',
      'content': 'foo',
    }], None)
    self.assert_multiline_in('<link rel="self" href="http://x/y" />', out)

  def test_attachments(self):
    got = atom.from_as1([{'object': {'attachments': [
      {'objectType': 'note', 'url': 'http://p', 'content': 'note content'},
      {'objectType': 'service', 'url': 'http://p', 'displayName': 'service name'},
      {'objectType': 'x', 'url': 'http://x'},
      {'objectType': 'image',
       'image': [{'url': 'http://pic'}, {'url': 'ignore'}],
      },
      {'objectType': 'article',
       'url': 'http://a',
       'content': 'article content',
       'author': {
         'displayName': 'Mr. Foo',
         'url': 'http://x/',
         'image': {'url': 'http://x/avatar.jpg'},
       },
      },
      {'objectType': 'note', 'content': 'quoted tweet with photo',
       'attachments': [{
         'objectType': 'image',
         'image': [{'url': 'http://quote/tweet/pic'}],
       }],
      },
      {'objectType': 'note', 'content': 'a comment'},
    ]}}], None)
    self.assert_multiline_in("""
<p>
<a class="link" href="http://p">
<span class="name">service name</span>
</a>
</p>
<p>
<a class="link" href="http://x">
</a>
</p>
<p>
<img class="u-photo" src="http://pic" alt="" />
</p>

<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<a class="u-url" href="http://p">p</a>
<div class="e-content p-name">
note content
</div>
</article>
</blockquote>

<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
quoted tweet with photo
</div>
<img class="u-photo" src="http://quote/tweet/pic" alt="" />
</article>
</blockquote>

<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
a comment
</div>
</article>
</blockquote>

<blockquote>
<article class="h-cite">
<data class="p-uid" value=""></data>
<span class="p-author h-card">
<a class="p-name u-url" href="http://x/">Mr. Foo</a>
<img class="u-photo" src="http://x/avatar.jpg" alt="" />
</span>
<a class="u-url" href="http://a">a</a>
<div class="e-content p-name">
article content
</div>
</article>
</blockquote>
""", got, ignore_blanks=True)

  def test_nested_quotes_newlines(self):
    got = atom.from_as1([{
      'objectType': 'note',
      'content': 'foo',
      'attachments': [{
        'objectType': 'note',
        'content': 'bar\nbar',
        'attachments': [{
          'objectType': 'note',
          'content': 'baz\nbaz',
          'attachments': [{
            'objectType': 'note',
            'content': 'biff\nbiff',
          }],
        }],
      }],
    }], None)
    self.assert_multiline_in("""
foo
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
bar<br>
bar
</div>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
baz<br>
baz
</div>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
biff<br>
biff
</div>
</article>
</article>
</article>
</blockquote>
""", got, ignore_blanks=True)

  def test_quote_only_url(self):
    got = atom.from_as1([{
      'objectType': 'note',
      'content': 'foo',
      'attachments': [{
        'objectType': 'note',
        'id': 'nostr:abc',
        'url': 'http://quoted/post',
      }],
    }], None)
    self.assert_multiline_in("""
foo
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value="nostr:abc"></data>
<data class="p-name" value=""></data>
<a class="u-url" href="http://quoted/post">quoted/post</a>
<div class="">
</div>
</article>
</blockquote>
""", got, ignore_blanks=True)

  def test_to_people(self):
    got = atom.from_as1([{
      'object': {
        'objectType': 'note',
        'content': 'an extended tweet reply',
        'to': [{
          'objectType': 'group',
          'alias': '@public',
        }, {
          'objectType': 'person',
          'url': 'https://twitter.com/A',
          'displayName': 'aye',
        }, {
          'objectType': 'person',
          'id': 'B',
          'url': 'https://twitter.com/B',
          'displayName': 'bee',
        }, {
          'id': 'https://www.w3.org/ns/activitystreams#Public'
        }, {
          'objectType': 'group',
          'alias': '@public',
        }],
      },
    }], None)
    self.assert_multiline_in("""
<p>In reply to <a class="h-card p-name u-url" href="https://twitter.com/A">aye</a>, <a class="h-card p-name u-url" href="https://twitter.com/B">bee</a>:</p>
""", got)

  def test_rels(self):
    got = atom.from_as1([], {}, rels={'foo': 'bar', 'baz': 'baj'})
    self.assert_multiline_in('<link rel="foo" href="bar" />', got)
    self.assert_multiline_in('<link rel="baz" href="baj" />', got)

  def test_xml_base(self):
    self.assert_multiline_in("""
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US"
      xmlns="http://www.w3.org/2005/Atom"
      xmlns:activity="http://activitystrea.ms/spec/1.0/"
      xmlns:georss="http://www.georss.org/georss"
      xmlns:ostatus="http://ostatus.org/schema/1.0"
      xmlns:thr="http://purl.org/syndication/thread/1.0"
      xml:base="http://my.xml/base">
""", atom.from_as1([], {}, xml_base='http://my.xml/base'))

  def test_html_to_atom(self):
    self.assert_multiline_equals("""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US"
      xmlns="http://www.w3.org/2005/Atom"
      xmlns:activity="http://activitystrea.ms/spec/1.0/"
      xmlns:georss="http://www.georss.org/georss"
      xmlns:ostatus="http://ostatus.org/schema/1.0"
      xmlns:thr="http://purl.org/syndication/thread/1.0"
      xml:base="https://my.site/">
<generator uri="https://granary.io/">granary</generator>
<id>https://my.site/feed</id>
<title>my title</title>

<logo>http://my/picture</logo>
<updated></updated>
<author>
 <activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
 <uri>http://my/site</uri>
 <name>My Name</name>
</author>

<link rel="alternate" href="https://my.site/feed" type="text/html" />
<link rel="alternate" href="http://my/site" type="text/html" />
<link rel="avatar" href="http://my/picture" />
<link rel="self" href="https://my.site/feed" type="application/atom+xml" />

<entry>

<author>
 <activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
 <uri>http://my/site</uri>
 <name>My Name</name>
</author>

  <activity:object-type>http://activitystrea.ms/schema/1.0/note</activity:object-type>

  <id>http://my/post</id>
  <title>my content
x
y
z
</title>

  <content type="html"><![CDATA[

my content
<pre>
  x
    y
 z
</pre>

  ]]></content>

  <link rel="alternate" type="text/html" href="http://my/post" />
  <link rel="ostatus:conversation" href="http://my/post" />
  <activity:verb>http://activitystrea.ms/schema/1.0/post</activity:verb>

  <published></published>
  <updated></updated>

  <link rel="self" href="http://my/post" />

</entry>

</feed>
""", atom.html_to_atom("""\
<div class="h-feed">
<div class="p-author h-card">
  <a class="p-name" href="http://my/site">My Name</a>
  <img src="http://my/picture" />
</div>

<span class="p-name">my title</span>

<article class="h-entry">
<a class="u-url" href="http://my/post" />
<div class="e-content">
my content
<pre>
  x
    y
 z
</pre>
</div>
</article>
</div>
""", 'https://my.site/feed'),
    ignore_blanks=True)

  def test_html_to_atom_fetch_author(self):
    """Based on http://tantek.com/ .
    https://github.com/snarfed/granary/issues/98
    https://github.com/kylewm/mf2util/issues/14
    """
    with self.assertRaises(AssertionError):
      # fetch_author requires url
      atom.html_to_atom('', fetch_author=True)

    html = """\
<body class="h-card vcard">
<img class="photo u-photo" src="photo.jpg" alt=""/>
<a class="u-url u-uid" rel="author" href="/author"></a>
<h1 class="p-name fn">Tantek Çelik</h1>

<div class="h-feed section stream" id="updates">
<span class="p-name"></span><ol>
<li class="h-entry hentry as-note">
<p class="p-name entry-title e-content entry-content article">
going to Homebrew Website Club
</p></li>
</ol></div></body>
"""

    with patch.object(util.session, 'get', return_value=requests_response(
        html, url='https://my.site/author',
        headers={'content-type': 'text/html; charset=utf-8'})) as mock_get:
      got = atom.html_to_atom(html, 'https://my.site/', fetch_author=True)
    self.assertEqual('https://my.site/author', mock_get.call_args.args[0])
    self.assert_multiline_in("""\
<author>
<activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
<uri>https://my.site/author</uri>
<name>Tantek Çelik</name>
</author>

<link rel="alternate" href="https://my.site/" type="text/html" />
<link rel="alternate" href="https://my.site/author" type="text/html" />
<link rel="avatar" href="https://my.site/photo.jpg" />
<link rel="self" href="https://my.site/" type="application/atom+xml" />

<entry>
<author>
<activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
<uri>https://my.site/author</uri>
<name>Tantek Çelik</name>
</author>
""", got, ignore_blanks=True)

  def test_html_to_atom_title_without_hfeed_name(self):
    self.assert_multiline_in("""\
<generator uri="https://granary.io/">granary</generator>
<id>https://my.site/feed</id>
<title>User feed for Unknown</title>
""", atom.html_to_atom("""\
<div class="h-feed">
  <span>unmarked feed title</span>
  <article class="h-entry">
    <p class="e-content">entry content</p>
  </article>
</div>
""", 'https://my.site/feed'),
    ignore_blanks=True)

  def test_media_tags_and_enclosures(self):
    got = atom.from_as1([{
      'object': {
        'content': 'foo bar',
        'attachments': [{
          'objectType': 'audio',
          'stream': {'url': 'http://a/podcast.mp3'},
          'url': 'unused',
        }, {
          'objectType': 'video',
          'stream': [
            {'url': 'http://a/vidjo/1.mov'},  # only the first is rendered
            {'url': 'http://a/vidjo/2.mov'},
          ],
          'image': {'url': 'http://thumb'},
          'url': 'also unused',
        }],
      },
    }], {})
    self.assert_multiline_in("""\
<p>
<audio class="u-audio" src="http://a/podcast.mp3" controls="controls">Your browser does not support the audio tag. <a href="http://a/podcast.mp3">Click here to listen directly.</a></audio>
</p>
<p>
<video class="u-video" src="http://a/vidjo/1.mov" controls="controls" poster="http://thumb">Your browser does not support the video tag. <a href="http://a/vidjo/1.mov">Click here to view directly. <img src="http://thumb" /></a></video>
</p>
""", got)
    self.assert_multiline_in("""\
<link rel="enclosure" href="http://a/podcast.mp3" type="audio/mpeg" />
<link rel="enclosure" href="http://a/vidjo/1.mov" type="video/quicktime" />
""", got, ignore_blanks=True)
    self.assertNotIn('unused', got)

  def test_list_object_types(self):
    got = atom.from_as1([{
      'object': {
        'objectType': ['note', 'article'],
        'content': 'foo bar',
        'to': [{
          'objectType': ['person', 'place'],
          'url': 'https://twitter.com/A',
          'displayName': 'aye',
        }],
        'tags': [{
          'objectType': ['hashtag'],
          'displayName': 'baz',
        }],
        'attachments': [{
          'objectType': ['audio'],
          'stream': {'url': 'http://a/podcast.mp3'},
        }, {
          'objectType': ['image'],
          'url': 'http://a/pic.jpg',
        }],
      },
    }], {})
    self.assert_multiline_in("""\
<activity:object-type>http://activitystrea.ms/schema/1.0/note</activity:object-type>
""", got)
    self.assert_multiline_in("""
<p>In reply to <a class="h-card p-name u-url" href="https://twitter.com/A">aye</a>:</p>
""", got)
    self.assert_multiline_in('<category term="baz" />', got)
    self.assert_multiline_in("""\
<link rel="enclosure" href="http://a/podcast.mp3" type="audio/mpeg" />
<link rel="enclosure" href="http://a/pic.jpg" type="image/jpeg" />
""", got, ignore_blanks=True)

  def test_reader_param_and_location(self):
    activity = {
      'object': {
        'content': 'foo',
        'location': {
          'displayName': 'My place',
          'url': 'http://my/place',
        },
      },
    }
    location = '<a class="p-name u-url" href="http://my/place">My place</a>'

    self.assert_multiline_in(
      location, atom.from_as1([activity], {}, reader=True))
    self.assertNotIn(
      location, atom.from_as1([activity], {}, reader=False))

  def test_image_outside_content(self):
    """image field (from e.g. mf2 u-photo) should be rendered in content.

    https://github.com/snarfed/granary/issues/113
    """
    activity = {
      'object': {
        'content': 'foo',
        'image': [
          {"url": "http://pics/1.jpg"},
          {"url": "http://pics/2.jpg"},
        ],
      },
    }

    self.assert_multiline_in("""\
<blockquote>
<img class="u-photo" src="http://pics/1.jpg" alt="" />
</blockquote>
<blockquote>
<img class="u-photo" src="http://pics/2.jpg" alt="" />
</blockquote>
""", atom.from_as1([activity], {}))

  def test_image_duplicated_in_content(self):
    """If an image is already in the content, don't render a duplicate.

    https://github.com/snarfed/granary/issues/113
    """
    activity = {
      'object': {
        'content': 'foo <img src="/1.jpg?foo"> bar',
        'image': [
          {"url": "http://pics/1.jpg?foo"},
          {"url": "http://pics/2.jpg"},
        ],
      },
    }

    got = atom.from_as1([activity], {})
    self.assertNotIn('<img class="u-photo" src="http://pics/1.jpg?foo" alt="" />', got)
    self.assert_multiline_in("""\
<blockquote>
<img class="u-photo" src="http://pics/2.jpg" alt="" />
</blockquote>
""", got)

  def test_image_duplicated_in_attachment(self):
    """If an image is also in an attachment, don't render a duplicate.

    https://github.com/snarfed/twitter-atom/issues/8
    """
    activity = {
      'object': {
        'content': 'foo bar',
        'image': [
          {'url': 'http://pics/1.jpg?x&y'},
          {'url': 'http://pics/2.jpg'},
        ],
        'attachments': [{
          'objectType': 'note',
          'image': {'url': 'http://pics/2.jpg'},
        }, {
          'objectType': 'image',
          'image': {'url': 'http://pics/1.jpg?x&y'},
        }],
      },
    }

    got = atom.from_as1([activity], {})
    self.assertEqual(1, got.count('<img class="u-photo" src="http://pics/1.jpg?x&amp;y" alt="" />'), got)
    self.assertIn('<link rel="enclosure" href="http://pics/1.jpg?x&amp;y"', got)
    self.assertNotIn('<link rel="enclosure" href="http://pics/2.jpg"', got, got)

  def test_image_attachment(self):
    got = atom.from_as1([{
      'object': {
        'content': 'foo bar',
        'attachments': [{
          'objectType': 'image',
          'mediaType': 'image/jpeg',
          'url': 'https://assets/img.jpeg',
        }],
      },
    }], {})
    self.assertIn('<img class="u-photo" src="https://assets/img.jpeg" alt="" />', got)
    self.assertIn('<link rel="enclosure" href="https://assets/img.jpeg"', got)

  def test_context_in_reply_to(self):
    """context.inReplyTo should be translated to thr:in-reply-to."""
    activity = {
      'context': {'inReplyTo': [{
        'id': 'the:orig',
        'url': 'http://orig',
      }]},
      'object': {'id': 'my:reply'},
    }

    self.assert_multiline_in(
      '<thr:in-reply-to ref="the:orig" href="http://orig" type="text/html" />',
      atom.from_as1([activity], {}))

  def test_object_in_reply_to(self):
    """inReplyTo should be translated to thr:in-reply-to."""
    activity = {'object': {
      'id': 'my:reply',
      'inReplyTo': [{
        'id': 'the:orig',
        'url': 'http://orig',
      }],
    }}

    self.assert_multiline_in(
      '<thr:in-reply-to ref="the:orig" href="http://orig" type="text/html" />',
      atom.from_as1([activity], {}))

  def test_object_in_reply_to_string(self):
    got = atom.from_as1([{'object': {
      'id': 'my:reply',
      'inReplyTo': 'the:orig',
    }}], {})
    self.assert_multiline_in(
      '<thr:in-reply-to ref="the:orig" href="the:orig" type="text/html" />', got)
    self.assertEqual(1, got.count('<thr:in-reply-to'))

  def test_context_in_reply_to_string(self):
    got = atom.from_as1([{
      'context': {'inReplyTo': 'the:orig'},
      'object': {'id': 'my:reply'},
    }], {})
    self.assert_multiline_in(
      '<thr:in-reply-to ref="the:orig" href="the:orig" type="text/html" />', got)
    self.assertEqual(1, got.count('<thr:in-reply-to'))

  def test_context_string(self):
    got = atom.from_as1([{
      'context': 'http://conver/sation',
      'object': {'id': 'my:post'},
    }], {})
    self.assertNotIn('<thr:in-reply-to', got)

  def test_author_email(self):
    """inReplyTo should be translated to thr:in-reply-to."""
    activity = {'object': {
      'content': 'foo',
      'author': {
        'displayName': 'Mrs. Foo',
        'email': 'mrs@foo.com',
      },
    }}

    self.assert_multiline_in("""\
<author>
<activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
<uri></uri>
<name>Mrs. Foo</name>
<email>mrs@foo.com</email>
</author>
""", atom.from_as1([activity], {}), ignore_blanks=True)

  def test_defaulter(self):
    empty = atom.Defaulter()
    d = atom.Defaulter({
        'a': 'x',
        'b': 3,
        'c': None,
        'd': {},
        'e': [],
        'f': {'1': 2, '3': {'4': 5}},
        'g': {'1': '2', '3': ['5', 6, {'7': [{'8': 9}]}]},
    })
    self.assertEqual('x', d['a'])
    self.assertIsNone(d['c'])
    self.assertEqual(empty, d['z'])
    self.assertEqual(empty, d['d']['z'])
    self.assertEqual(2, d['f']['1'])
    self.assertEqual(5, d['f']['3']['4'])
    self.assertEqual(empty, d['f']['9'])
    self.assertEqual(empty, d['g']['9'])
    self.assertEqual(6, d['g']['3'][1])
    self.assertEqual(empty, d['g']['3'][2]['9'])
    self.assertEqual(empty, d['g']['3'][2]['7'][0]['9'])

    # just check that we don't crash
    # https://console.cloud.google.com/errors/detail/CJjqo87j4IjM8AE;time=P30D?project=bridgy-federated
    str(atom.Defaulter(atom.Defaulter({'x': 'y'})))

  def test_multiple_objects_uses_first(self):
    activity = {
      'objectType': 'activity',
      'verb': 'share',
      'url': 'https://martymcgui.re/2018/06/20/162314/',
      'object': [{
        'url': 'https://jonathanprozzi.net/indieweb/homebrew-website-club-baltimore-wednesday-june-27-2018/'
      }, {
        'objectType': 'note',
        'displayName': 'Homebrew Website Club Baltimore: Wednesday June 27, 2018',
        'url': 'https://jonathanprozzi.net/indieweb/homebrew-website-club-baltimore-wednesday-june-27-2018/'
      }]
    }
    self.assert_multiline_in("""
<content type="html"><![CDATA[
<a href="https://jonathanprozzi.net/indieweb/homebrew-website-club-baltimore-wednesday-june-27-2018/">shared this.</a>
]]></content>
""", atom.from_as1([activity], {}), ignore_blanks=True)

  def test_image_lists(self):
    activity = {
      'objectType': 'activity',
      'verb': 'share',
      'object': {
        'actor': {
          'image': [{'url': 'http://pic'}],
        },
        'attachments': [{
          'objectType': 'image',
          'image': [{'url': 'http://att'}],
        }, {
          'objectType': 'image',
          'image': ['http://att/2'],
        }],
      },
    }

    def check():
      got = atom.from_as1(copy.deepcopy(activity), {})
      self.assert_multiline_in('<img src="http://pic" />', got)
      self.assert_multiline_in('<link rel="enclosure" href="http://att"', got)

    check()

    obj = activity['object']
    obj['actor']['image'] = obj['actor']['image'][0]
    obj['attachments'][0]['image'] = obj['attachments'][0]['image'][0]
    check()

  def test_summary(self):
    """inReplyTo should be translated to thr:in-reply-to."""
    activity = {'object': {
      'summary': 'foo &',
      'content': 'bar',
    }}

    self.assert_multiline_in("""\
<summary>foo &amp;</summary>
<content type="html"><![CDATA[
bar
]]></content>
""", atom.from_as1([activity], {}), ignore_blanks=True)

  def test_bare_string_object(self):
    activity = {
      'objectType': 'activity',
      'verb': 'rsvp-yes',
      'object': 'https://2020.indieweb.org/east',
    }
    expected = """\
<activity:verb>http://activitystrea.ms/schema/1.0/rsvp-yes</activity:verb>
<activity:object>https://2020.indieweb.org/east</activity:object>
"""
    self.assert_multiline_in(expected, atom.from_as1(activity, {}),
                             ignore_blanks=True)
    self.assert_multiline_in(expected, atom.from_as1([activity], {}),
                             ignore_blanks=True)

  def test_actor_url_with_displayName(self):
    # https://console.cloud.google.com/errors/detail/CJjqo87j4IjM8AE;time=P30D?project=bridgy-federated
    self.assertNotIn('Defaulter', atom.from_as1({
      'actor': {
        'url': {
          'displayName': 'Twitter',
          'value': 'https://vis.social/@codingchaos'
        },
      },
    }))

  def test_to_as1_author_username(self):
    self.assert_multiline_in("""\
<author>
<activity:object-type>http://activitystrea.ms/schema/1.0/person</activity:object-type>
<uri></uri>
<name>alice</name>
</author>
""", atom.from_as1({
      'author': {
        'username': 'alice',
      },
      'content': 'foo bar',
    }), ignore_blanks=True)

  def test_extract_entries_feed_multiple(self):
    got = atom.extract_entries(f"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US"
      xmlns="http://www.w3.org/2005/Atom"
      xmlns:activity="http://activitystrea.ms/spec/1.0/"
      xmlns:georss="http://www.georss.org/georss"
      xmlns:ostatus="http://ostatus.org/schema/1.0"
      >
<entry>{INSTAGRAM_ENTRY_BODY}</entry>
<entry>{INSTAGRAM_ENTRY_BODY}</entry>
</feed>
""")
    self.assertEqual(2, len(got))
    self.assertEqual(got[0], got[1])

  def test_extract_entries_feed_single_entry(self):
    got = atom.extract_entries(f"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US"
      xmlns="http://www.w3.org/2005/Atom"
      xmlns:activity="http://activitystrea.ms/spec/1.0/"
      xmlns:georss="http://www.georss.org/georss"
      xmlns:ostatus="http://ostatus.org/schema/1.0"
      >
<entry>{INSTAGRAM_ENTRY_BODY}</entry>
</feed>
""")
    self.assertEqual(1, len(got))

  def test_extract_entries_feed_empty(self):
    got = atom.extract_entries(f"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xml:lang="en-US" xmlns="http://www.w3.org/2005/Atom">
</feed>
""")
    self.assertEqual([], got)

  def test_extract_entries_entry(self):
    got = atom.extract_entries(f"""\
<?xml version="1.0" encoding="UTF-8"?>
<entry xml:lang="en-US"
      xmlns="http://www.w3.org/2005/Atom"
      xmlns:activity="http://activitystrea.ms/spec/1.0/"
      xmlns:georss="http://www.georss.org/georss"
      xmlns:ostatus="http://ostatus.org/schema/1.0"
      >
{INSTAGRAM_ENTRY_BODY}
</entry>
""")
    self.assertEqual(1, len(got))

