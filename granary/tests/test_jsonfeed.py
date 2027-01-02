"""Unit tests for jsonfeed.py."""
from webutil import testutil

from ..jsonfeed import from_as1, to_as1


class JsonFeedTest(testutil.TestCase):

  def test_from_as1_empty(self):
    self.assert_equals({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'JSON Feed',
    }, from_as1([], {}))

  def test_from_as1_extra_fields(self):
    self.assert_equals({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'a something',
      'feed_url': 'http://a/feed',
      'home_page_url': 'http://a/home',
    }, from_as1(
      [], {}, title='a something', feed_url='http://a/feed',
      home_page_url='http://a/home'))

  def test_from_as1_skip_people(self):
    self.assert_equals({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'JSON Feed',
    }, from_as1([{
      'objectType': 'person',
      'displayName': 'somebody',
    }], {}))

  def test_from_as1_no_content(self):
    self.assert_equals({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'JSON Feed',
      'items': [{
        'image': 'http://no/content',
        'content_text': '',
      }],
    }, from_as1([{
      'image': [{'url': 'http://no/content'}],
    }], {}))

  def test_from_as1_name_is_not_title(self):
    self.assert_equals([{
      'content_html': 'a microblog post',
    }], from_as1([{
      'content': 'a microblog post',
      'displayName': 'a microblog post',
    }], {})['items'])

  def test_tags_round_trip(self):
    feed = from_as1([{
      'content': 'hi',
      'tags': [
        {'objectType': 'hashtag', 'displayName': 'foo'},
        {'displayName': 'bar baz'},
        {'objectType': 'person', 'displayName': 'someone',
         'url': 'http://someone/'},
        {'verb': 'like', 'displayName': 'liked'},
      ],
    }], {})
    self.assert_equals(['foo', 'bar baz'], feed['items'][0]['tags'])

    activities, _ = to_as1({'items': [{
      'id': 'http://my/post',
      'content_text': 'hi',
      'tags': ['foo', 'bar baz'],
    }]})
    self.assert_equals([
      {'objectType': 'hashtag', 'displayName': 'foo'},
      {'objectType': 'hashtag', 'displayName': 'bar baz'},
    ], activities[0]['tags'])

  def test_to_as1_malformed_tags(self):
    for tags in 'foo', [None, 3, ''], None:
      activities, _ = to_as1({'items': [{'content_text': 'hi', 'tags': tags}]})
      self.assertNotIn('tags', activities[0])

  def test_from_as1_image_attachment(self):
    self.assert_equals([{
      'content_html': '<p>\n<img class="u-photo" src="http://pict/ure.jpg" alt="" />\n</p>',
      'attachments': [{
        'url': 'http://pict/ure.jpg',
        'mime_type': 'image/jpeg',
      }],
    }], from_as1([{
      'attachments': [{'image': {'url': 'http://pict/ure.jpg'}}],
    }], {})['items'])

  def test_from_as1_other_attachment_types(self):
    [item] = from_as1([{
      'attachments': [{
        'url': 'http://quoted/tweet',
        'objectType': 'note',
      }, {
        'url': 'http://some/one',
        'objectType': 'person',
      }],
    }], {})['items']
    self.assertEqual(['content_html'], list(item.keys()))
    self.assert_html_equals("""\
<p>
<a class="link" href="http://some/one">
</a>
</p>
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<data class="p-name" value=""></data>
<a class="u-url" href="http://quoted/tweet">quoted/tweet</a>
<div class="">
</div>
</article>
</blockquote>
""", item['content_html'])

  def test_from_as1_quote_without_url(self):
    [item] = from_as1([{
      'content': 'foo',
      'attachments': [{
        'objectType': 'note',
        'content': 'bar',
      }],
    }], {})['items']
    self.assertEqual(['content_html'], list(item.keys()))
    self.assert_html_equals("""\
foo
<blockquote>
<article class="u-quotation-of h-cite">
<data class="p-uid" value=""></data>
<div class="e-content p-name">
bar
</div>
</article>
</blockquote>
""", item['content_html'])

  def test_from_as1_image_not_dict(self):
    """
    https://console.cloud.google.com/errors/detail/CMnZ6r6AlaXUSg;time=P30D?project=granary-demo
    """
    self.assert_equals([{'content_html': """\
<p>
<img class="u-photo" src="https://att/image" alt="" />
</p>"""}], from_as1([{
      'attachments': [{
        'image': 'https://att/image',
      }],
    }], {})['items'])

  def test_from_as1_not_list(self):
    for bad in None, 3, 'asdf', {'not': 'a list'}:
      with self.assertRaises(TypeError):
        from_as1(bad)

  def test_from_as1_string_object_actor(self):
    self.assert_equals([{
      'id': 'http://example.com/original/post',
      'content_text': '',
    }], from_as1([{
      'objectType': 'activity',
      'verb': 'like',
      'object': 'http://example.com/original/post',
      'actor': 'http://example.com/author-456'
    }])['items'])

  def test_from_as1_note_article(self):
    activities, _ = to_as1({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'JSON Feed',
      'items': [{
        'content_text': 'foo bar',
        'authors': [{
          'name': 'Alice',
          'url': 'http://it/me',
          'avatar': 'http://my/pic.jpg',
        }],
      }, {
        'id': 'http://my/article',
        'title': 'a thing I wrote',
        'content_html': 'its <em>gud</em>',
        'url': 'http://read/this',
      }],
    })

    self.assert_equals([{
      'objectType': 'note',
      'content': 'foo bar',
      'author': {
        'displayName': 'Alice',
        'url': 'http://it/me',
        'image': 'http://my/pic.jpg',
      },
    }, {
      'objectType': 'article',
      'id': 'http://my/article',
      'title': 'a thing I wrote',
      'content': 'its <em>gud</em>',
      'url': 'http://read/this',
    }], activities)

  def test_to_as1_attachment_extra_list(self):
    """Originally seen in:
    https://console.cloud.google.com/errors/CPyvpeH077rvIg
    https://www.macstories.net/feed/json
    """
    with self.assertRaises(ValueError):
      to_as1({
        'items': [{
          'attachments': [[{'content': 'foo'}]],
        }]
      })

  def test_to_as1_not_jsonfeed(self):
    """Based on this JSON, which isn't JSON Feed:

    http://blogs.adobe.com/adobemarketingcloudjapan/feed-json-adobemarketingcloudjapan/

    https://console.cloud.google.com/errors/2337929195804363905
    """
    with self.assertRaises(ValueError):
      to_as1([{
        'id': 7,
        'date': 'July 11, 2017',
        'title': 'Adobe Digital Insights: 音声認識機能は次の破壊的技術革新となるか',
        'catname': 'Adobe Digital Insights',
        'tags': 'ADI',
        'description': '音声認識機能は新しいコンセプトではありませんが、人工知能 (AI) とマシンラーニングの進歩により、近年採用される機会が増えています。アドビが公開したAdobe Digital Insights (ADI) の最新のレポートによると、音声認識デバイスの市場競争が激化していることが明らかになりました。',
        'subdescription': '音声認識機能は新しいコンセプトではありませんが、人工知能 (AI) とマシンラーニングの進歩により、近年採用される機会が増えています。アドビが公開したAdobe Digital Insights (ADI) の最新のレポートによると、音声認識デバイスの市場競争が激化していることが明らかになりました。',
        'document': 'http://blogs.adobe.com/adobemarketingcloudjapan/2017/07/11/adi-voice-report/',
        'iconUrl': 'http://blogs.adobe.com/adobemarketingcloudjapan/files/2017/07/1046x616_Voice-Assistants-Are-Poised-To-Be-The-Next-Tech-Disruptor-Static-1024x603.jpg'
      }])

  def test_to_as1_singular_author(self):
    # JSON Feed 1.0's singular author is deprecated in 1.1 but remains
    # valid; authors takes precedence when both are present.
    # https://jsonfeed.org/version/1.1/#deprecations
    activities, actor = to_as1({
      'version': 'https://jsonfeed.org/version/1',
      'author': {
        'name': 'Feed Author',
        'url': 'http://feed/author',
        'avatar': 'http://feed/pic.jpg',
      },
      'items': [{
        'content_text': 'hi',
      }, {
        'content_text': 'hello',
        'author': {
          'name': 'Item Author',
          'url': 'http://item/author',
          'avatar': 'http://item/pic.jpg',
        },
      }, {
        'content_text': 'hey',
        'author': {'name': 'Old Author'},
        'authors': [{'name': 'New Author'}],
      }],
    })

    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Feed Author',
      'url': 'http://feed/author',
      'image': [{'url': 'http://feed/pic.jpg'}],
    }, actor)
    self.assert_equals([{
      'objectType': 'note',
      'content': 'hi',
      'author': {
        'displayName': 'Feed Author',
        'url': 'http://feed/author',
        'image': 'http://feed/pic.jpg',
      },
    }, {
      'objectType': 'note',
      'content': 'hello',
      'author': {
        'displayName': 'Item Author',
        'url': 'http://item/author',
        'image': 'http://item/pic.jpg',
      },
    }, {
      'objectType': 'note',
      'content': 'hey',
      'author': {'displayName': 'New Author'},
    }], activities)

  def test_to_as1_singular_author_not_dict(self):
    # A non-dict singular author is ignored, not an error: it wasn't read
    # at all before, so such feeds converted fine without an author.
    activities, actor = to_as1({
      'author': 'Ms. Foo',
      'items': [{'content_text': 'hi', 'author': 'Ms. Foo'}],
    })
    self.assert_equals({'objectType': 'person'}, actor)
    self.assert_equals([{
      'objectType': 'note',
      'content': 'hi',
    }], activities)

  def test_to_as1_author_not_dict(self):
    """Based on output from https://rss2json.com/

    https://console.cloud.google.com/errors/detail/COO65cat_4niTQ?project=granary-demo
    """
    with self.assertRaises(ValueError):
      to_as1({'items': [{'authors': ['Ms. Foo']}]})

  def test_from_as1_author_not_dict(self):
    """https://console.cloud.google.com/errors/detail/CN-yh-3M7crdLA;time=P30D?project=granary-demo"""
    self.assertEqual({
      'version': 'https://jsonfeed.org/version/1.1',
      'title': 'JSON Feed',
      'items': [{
        'content_text': '',
      }],
    }, from_as1([{
      'author': 'http://foo',
    }]))

  def test_convert_newlines_to_brs(self):
    """https://github.com/snarfed/granary/issues/456"""
    got = from_as1([{
      'content': 'foo\nbar\nbaz',
    }])
    self.assert_equals("""\
foo<br />
bar<br />
baz
""", got['items'][0]['content_html'])
