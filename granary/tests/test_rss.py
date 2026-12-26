"""Unit tests for rss.py."""
from .. import rss
from webutil import testutil


class RssTest(testutil.TestCase):

  def test_from_as1_bad_published_datetime(self):
    self.assert_multiline_in("""
<item>
  <title>my post</title>
  <link>http://perma/link</link>
  <description><![CDATA[something
""",
      rss.from_as1([{
        'url': 'http://perma/link',
        'objectType': 'article',
        'displayName': 'my post',
        'content': 'something',
        'published': '2019',
      }], feed_url='http://this'),
      ignore_blanks=True)

  def test_from_as1_unknown_mime_type(self):
    got = rss.from_as1([{
      'url': 'http://perma/link',
      'objectType': 'article',
      'displayName': 'my post',
      'attachments': [{
        'objectType': 'video',
        'stream': {'url': 'http://a/podcast.foo'},
      }],
    }], feed_url='http://this')

    self.assert_multiline_in("""
<item>
<title>my post</title>
<link>http://perma/link</link>
<description><![CDATA[
""", got, ignore_blanks=True)
    self.assert_multiline_in("""
<guid isPermaLink="true">http://perma/link</guid>
<enclosure url="http://a/podcast.foo" length="0" type=""/>
</item>""", got, ignore_blanks=True)

  def test_from_as1_published_updated_bad_type(self):
    for field in 'published', 'updated':
      got = rss.from_as1([{
        field: {'a': 3},
        'content': 'foo bar',
      }], feed_url='http://this')
      self.assertNotIn(field, got)

  def test_from_as1_hashtag(self):
    for field in 'published', 'updated':
      got = rss.from_as1([{
        'content': 'foo bar',
        'attachments': [{
          'objectType': 'audio',
          'stream': {'url': 'http://a/podcast.mp3'},
        }],
        'tags': [{
          'displayName': '#ahashtag'
        }],
      }], feed_url='http://this')
      self.assertNotIn(field, got)

  def test_from_as1_share_string_object_with_content(self):
    got = rss.from_as1([{
      'objectType': 'activity',
      'verb': 'share',
      'object': 'https://fireburn.ru/posts/1617172734',
      'content': 'foo bar',
    }], feed_url='http://this')
    self.assertIn('foo bar', got)

  def test_from_as1_share_string_object(self):
    got = rss.from_as1([{
      'objectType': 'activity',
      'verb': 'share',
      'object': {
        'author': {
          'objectType': 'person',
          'displayName': 'Bob',
          'url': 'http://example.com/bob',
        },
        'content': 'The original post',
        'url': 'http://example.com/original/post',
        'objectType': 'article',
      },
    }], feed_url='http://this')
    self.assert_multiline_in("""
<description><![CDATA[Shared <a href="http://example.com/original/post">a post</a> by <span class="h-card">
<a class="p-name u-url" href="http://example.com/bob">Bob</a>
</span>
The original post]]></description>
""", got, ignore_blanks=True)

  def test_from_as1_missing_objectType_verb(self):
    self.assert_multiline_in("""
<item>
<description><![CDATA[foo bar]]></description>
<author>alice@example.com (Alice)</author>
</item>

<item>
<title>a thing I wrote</title>
<link>http://read/this</link>
<description><![CDATA[its gud]]></description>
<guid isPermaLink="true">http://read/this</guid>
</item>
""", rss.from_as1([{
    'object': {
      'objectType': 'note',
      'content': 'foo bar',
      'author': {
        'displayName': 'Alice',
        'url': 'http://it/me',
        'image': 'http://my/pic.jpg',
        'email': 'alice@example.com',
      },
    },
  }, {
    'object': {
      'objectType': 'article',
      'id': 'http://my/article',
      'title': 'a thing I wrote',
      'summary': 'its gud',
      'url': 'http://read/this',
    },
  }], feed_url='http://this'), ignore_blanks=True)

  def test_from_as1_item_with_two_enclosures(self):
    got = rss.from_as1([{
      'attachments': [{
        'objectType': 'audio',
        'stream': {'url': 'http://a/podcast.mp3'},
      }, {
        'objectType': 'video',
        'stream': {'url': 'http://a/vidjo.mov'},
      }],
    }], feed_url='http://this')
    self.assert_multiline_in(
      '<enclosure url="http://a/podcast.mp3" length="0" type="audio/mpeg"/>', got)
    self.assertNotIn(
      '<enclosure url="http://a/vidjo.mov" length="0" type="video/quicktime"/>', got)

  def test_from_as1_item_with_image_enclosure(self):
    got = rss.from_as1([{
      'objectType': 'note',
      'image': [{
        'url': 'http://pic.png',
        'mimeType': 'image/png',
      }],
    }], feed_url='http://this')
    self.assert_multiline_in('<enclosure url="http://pic.png" length="0" type="image/png"/>', got)

  def test_from_as1_item_with_audio_and_image_enclosures(self):
    # RSS items can only have one enclosure; the audio (podcast) enclosure
    # shouldn't be silently replaced by the image enclosure.
    got = rss.from_as1([{
      'objectType': 'note',
      'attachments': [{
        'objectType': 'audio',
        'stream': {'url': 'http://a/podcast.mp3'},
      }],
      'image': [{
        'url': 'http://pic.png',
        'mimeType': 'image/png',
      }],
    }], feed_url='http://this')
    self.assert_multiline_in(
      '<enclosure url="http://a/podcast.mp3" length="0" type="audio/mpeg"/>', got)
    self.assertNotIn('<enclosure url="http://pic.png"', got)

  def test_from_as1_item_with_urlless_audio_and_image_enclosures(self):
    # A stream attachment without a URL adds no enclosure, so it
    # shouldn't block the image enclosure.
    got = rss.from_as1([{
      'objectType': 'note',
      'attachments': [{
        'objectType': 'audio',
        'stream': {},
      }],
      'image': [{
        'url': 'http://pic.png',
        'mimeType': 'image/png',
      }],
    }], feed_url='http://this')
    self.assert_multiline_in(
      '<enclosure url="http://pic.png" length="0" type="image/png"/>', got)

  def test_from_as1_item_with_two_image_enclosures(self):
    got = rss.from_as1([{
      'objectType': 'note',
      'image': [{
        'url': 'http://one.png',
        'mimeType': 'image/png',
      }, {
        'url': 'http://two.png',
        'mimeType': 'image/png',
      }],
    }], feed_url='http://this')
    self.assert_multiline_in(
      '<enclosure url="http://one.png" length="0" type="image/png"/>', got)
    self.assertNotIn('<enclosure url="http://two.png"', got)

  def test_render_html_image(self):
    got = rss.from_as1([{
      'objectType': 'note',
      'image': ['http://pic/ture.jpeg'],
    }], feed_url='http://this')
    self.assert_multiline_in(
      '<img class="u-photo" src="http://pic/ture.jpeg" alt="" />', got)

  def test_hfeed_photo(self):
    got = rss.from_as1([], feed_url='http://this', hfeed={
      'type': ['h-feed'],
      'properties': {
        'name': ['2toPonder'],
        'photo': ['https://a/photo'],
      }})
    self.assert_multiline_in("""\
<image>
  <url>https://a/photo</url>
  <title>-</title>
  <link>http://this</link>
</image>""", got)

  def test_from_as1_content_html(self):
    got = rss.from_as1([{
        'objectType': 'note',
        'content': '<x>A</x> <y> <z>B C</z>',
      }], feed_url='http://this')
    self.assert_multiline_in("""\
<description><![CDATA[<x>A</x> <y> <z>B C</z>]]></description>
""", got)

  def test_to_as1_content_html(self):
    self.assert_equals({
        'objectType': 'note',
        'content': '<a href="http://a">A</a>  <em>B C</em>',
      }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <description><![CDATA[<a href="http://a">A</a> <y> <em>B C</em>]]></description>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_content_encoded_preferred_over_description(self):
    # WordPress-style feeds put an excerpt in <description> and the full
    # body in <content:encoded>; the full body should win.
    self.assert_equals({
        'objectType': 'article',
        'displayName': 'my title',
        'content': '<p>full body</p>',
      }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>my title</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[<p>full body</p>]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_media_description_html_not_content(self):
    # <media:description type="html"> is image alt text, not the post
    # body, even though feedparser puts it in entry.content as text/html.
    self.assert_equals({
        'objectType': 'note',
        'content': 'post text',
        'image': [{
          'url': 'http://example.com/a.png',
          'mimeType': 'image/png',
          'displayName': 'alt text',
        }],
      }, rss.to_as1("""\
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel>
  <item>
    <description>post text</description>
    <media:content url="http://example.com/a.png" type="image/png">
      <media:description type="html">alt text</media:description>
    </media:content>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_itunes_summary_not_content(self):
    # <itunes:summary> with HTML also lands in entry.content as
    # text/html; it shouldn't replace the description.
    self.assert_equals({
        'objectType': 'note',
        'content': 'description text',
      }, rss.to_as1("""\
<rss version="2.0"
     xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
  <item>
    <description>description text</description>
    <itunes:summary>&lt;p&gt;itunes summary&lt;/p&gt;</itunes:summary>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_empty_content_encoded(self):
    # Empty markup in <content:encoded> shouldn't win over real text.
    for encoded in ('<p></p>', '<p>&nbsp;</p>'):
      self.assert_equals({
          'objectType': 'note',
          'content': 'real text',
        }, rss.to_as1(f"""\
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <description>real text</description>
    <content:encoded><![CDATA[{encoded}]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_content_encoded_title_prefix(self):
    # A truncated title that's a prefix of the full body's plain text
    # still makes this a note, without displayName, even though the
    # body itself is HTML.
    self.assert_equals({
        'objectType': 'note',
        'content': '<p>lorem ipsum foo</p>',
      }, rss.to_as1("""\
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>lorem ips…</title>
    <description>lorem ipsum foo</description>
    <content:encoded><![CDATA[<p>lorem ipsum foo</p>]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_content_encoded_sanitized_by_feedparser(self):
    # Content comes from feedparser, not the raw XML, so script tags
    # and event handlers in <content:encoded> are stripped.
    self.assert_equals({
        'objectType': 'article',
        'displayName': 'my title',
        'content': '<p>full <a>body</a></p>',
      }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>my title</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[<p>full <script>alert(1)</script><a onclick="x()">body</a></p>]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_content_encoded_title_heading(self):
    # An article whose body starts with its title as a heading keeps
    # its title and stays an article.
    self.assert_equals({
        'objectType': 'article',
        'displayName': 'My title',
        'content': '<h1>My title</h1><p>body text</p>',
      }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>My title</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[<h1>My title</h1><p>body text</p>]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_content_encoded_non_utf8(self):
    # A feed declaring a non-UTF-8 encoding: feedparser decodes it, so
    # the full body still wins and isn't garbled.
    feed = """\
<?xml version='1.0' encoding='ISO-8859-1'?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>caf\xe9 title</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[<p>caf\xe9 full body</p>]]></content:encoded>
  </item>
</channel>
</rss>
""".encode('iso-8859-1')
    self.assert_equals({
        'objectType': 'article',
        'displayName': 'caf\xe9 title',
        'content': '<p>caf\xe9 full body</p>',
      }, rss.to_as1(feed)[0]['object'])

  def test_to_as1_non_utf8_str(self):
    # Real callers pass str, already decoded, even when the feed
    # declares a non-UTF-8 encoding. That must not raise (GB2312,
    # Shift_JIS and EUC-KR did) or garble/fall back to the excerpt
    # (ISO-8859-1 did), with or without <content:encoded>.
    for encoding, title, body in (
        ('GB2312', '中文标题', '中文全文内容'),
        ('Shift_JIS', '日本語タイトル', '日本語の全文'),
        ('EUC-KR', '한국어 제목', '한국어 본문'),
        ('ISO-8859-1', 'café title', 'café full body'),
    ):
      self.assert_equals({
          'objectType': 'article',
          'displayName': title,
          'content': f'<p>{body}</p>',
        }, rss.to_as1(f"""\
<?xml version='1.0' encoding='{encoding}'?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>{title}</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[<p>{body}</p>]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'], msg=encoding)
      self.assert_equals({
          'objectType': 'article',
          'displayName': title,
          'content': 'short excerpt',
        }, rss.to_as1(f"""\
<?xml version='1.0' encoding='{encoding}'?>
<rss version="2.0">
<channel>
  <item>
    <title>{title}</title>
    <description>short excerpt</description>
  </item>
</channel>
</rss>
""")[0]['object'], msg=encoding)

  def test_to_as1_title_prefix_note(self):
    # A title that's an exact prefix of the content is a note even
    # without an ellipsis, including when the HTML body has paragraph
    # breaks inside the title's span.
    for encoded in ('<p>lorem ipsum foo</p>',
                    '<p>lorem</p><p>ipsum foo</p>'):
      self.assert_equals({
          'objectType': 'note',
          'content': encoded,
        }, rss.to_as1(f"""\
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <item>
    <title>lorem ipsum</title>
    <description>short excerpt</description>
    <content:encoded><![CDATA[{encoded}]]></content:encoded>
  </item>
</channel>
</rss>
""")[0]['object'], msg=encoded)

  def test_to_as1_title_whitespace_and_lt_note(self):
    # Plain text posts whose title contains double spaces, a newline
    # and '<' are still notes when the title prefixes the content.
    self.assert_equals({
        'objectType': 'note',
        'content': 'a  b\nc < d e f',
      }, rss.to_as1(
"""\
<rss version="2.0">
<channel>
  <item>
    <title>a  b
c &lt; d</title>
    <description>a  b
c &lt; d e f</description>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_title_html(self):
    got = rss.from_as1([{
        'objectType': 'article',
        'displayName': '<x>A</x> <y> <z>B C</z>',
      }], feed_url='http://this')
    self.assert_multiline_in("""\
<item>
<title>A  B C</title>
""", got)

  def test_author(self):
    got = rss.from_as1([{
        'content': 'foo bar',
        'author': {
          'objectType':'person',
          'displayName':'Mrs. Baz',
          'email': 'baz@example.com',
        },
      }], feed_url='http://this')
    self.assert_multiline_in('<author>baz@example.com (Mrs. Baz)</author>', got)

  def test_author_string_id(self):
    got = rss.from_as1([{
        'content': 'foo bar',
        'author': 'tag:bob',  # should be ignored for RSS
      }], feed_url='http://this')
    self.assertNotRegex(got, r'<author>.*</author>')

  def test_order(self):
    got = rss.from_as1([
      {'content': 'first'},
      {'content': 'second'},
    ], feed_url='http://this')
    self.assertLess(got.find('<description><![CDATA[first]]></description>'),
                    got.find('<description><![CDATA[second]]></description>'))

  def test_to_as1_title_object_type_article(self):
    self.assert_equals({
      'objectType': 'article',
      'content': 'some text',
      'displayName': 'my title',
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <title>my title</title>
    <description>some text</description>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_title_is_description_object_type_note(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'lorem ipsum foosum barsum',
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <title>lorem ipsum foosum barsum</title>
    <description>lorem ipsum foosum barsum</description>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_title_is_ellipsized_description_object_type_note(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'lorem ipsum foosum barsum',
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <title>lorem ips…</title>
    <description>lorem ipsum foosum barsum</description>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_media_content_image(self):
    """Based on Mastodon's RSS. https://github.com/snarfed/granary/issues/674"""
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo bar',
      'image': [{
        'url': 'https://files.mastodon.social/abc.png',
        'mimeType': 'image/png',
        'length': 97310,
        'displayName': 'some alt text',
      }, {
        'url': 'https://files.mastodon.social/def.jpg',
      }],
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0" xmlns:webfeeds="http://webfeeds.org/rss/1.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel>
  <item>
    <description>foo bar</description>
    <media:content url="https://files.mastodon.social/abc.png" type="image/png" fileSize="97310" medium="image">
      <media:description type="plain">some alt text</media:description>
    </media:content>
    <media:content url="https://files.mastodon.social/def.jpg" />
    </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_image_enclosure(self):
    self.assert_equals({
      'objectType': 'note',
      'image': [{
        'url': 'http://pic',
        'mimeType': 'image/jpeg',
      }],
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <enclosure url="http://pic" type="image/jpeg" />
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_multiple_categories(self):
    self.assert_equals({
      'objectType': 'note',
      'tags': [{
        'displayName': 'a',
      }, {
        'displayName': 'b',
      }],
    }, rss.to_as1(
"""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0">
<channel>
  <item>
    <category>a</category>
    <category>b</category>
  </item>
</channel>
</rss>
""")[0]['object'])

  def test_to_as1_overflow_date(self):
    """Test handling dates that cause OverflowError in dateutil.parser.

    Some RSS feeds have dcterms:modified values that are Unix timestamps
    in milliseconds, but dateutil.parser tries to parse them as years,
    causing OverflowError.

    https://console.cloud.google.com/errors/detail/CJSO5amVvMDSJQ;locations=global;time=P30D?project=bridgy-federated
    """
    self.assert_equals({
      'objectType': 'article',
      'id': 'http://example.com/post',
      'url': 'http://example.com/post',
      'content': 'Test content',
      'displayName': 'Test Post',
      'published': '2025-09-03T14:20:35+00:00',
    }, rss.to_as1("""\
<?xml version='1.0' encoding='UTF-8'?>
<rss version="2.0" xmlns:dcterms="http://purl.org/dc/terms/">
<channel>
  <item>
    <link>http://example.com/post</link>
    <title>Test Post</title>
    <description>Test content</description>
    <pubDate>Wed, 3 Sep 2025 14:20:35 +0000</pubDate>
    <dcterms:modified>1756909235000</dcterms:modified>
  </item>
</channel>
</rss>
""")[0]['object'])
