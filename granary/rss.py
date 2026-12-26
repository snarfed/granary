"""Convert between ActivityStreams and RSS 2.0.

RSS 2.0 spec: http://www.rssboard.org/rss-specification

Feedgen docs: https://feedgen.kiesow.be/

Apple iTunes Podcasts feed requirements:
https://help.apple.com/itc/podcasts_connect/#/itc1723472cb

Notably:

* Valid RSS 2.0.
* Each podcast item requires ``<guid>``.
* Images should be JPEG or PNG, 1400x1400 to 3000x3000.
* HTTP server that hosts assets and files should support range requests.
"""
from datetime import datetime, time, timezone
import logging
from itertools import zip_longest
import mimetypes
import re
from xml.etree import ElementTree

import dateutil.parser
from feedgen.feed import FeedGenerator
import feedparser
import mf2util
from webutil import util

from . import as1, microformats2
from .source import Source

logger = logging.getLogger(__name__)

CONTENT_TYPE = 'application/rss+xml; charset=utf-8'
CONTENT_TYPE_RDF = 'application/rdf+xml'


def from_as1(activities, actor=None, title=None, feed_url=None,
             home_page_url=None, hfeed=None, multiple=False):
  """Converts ActivityStreams activities to an RSS 2.0 feed.

  Args:
    activities (sequence): of ActivityStreams activity dicts
    actor (dict): ActivityStreams actor, author of the feed
    title (str): the feed title
    feed_url (str): the URL for this RSS feed
    home_page_url (str): the home page URL
    hfeed (dict): parsed mf2 ``h-feed``, if available
    multiple (bool): unused, for compatibility with other from_as1 functions

  Returns:
    str: RSS 2.0 XML
  """
  try:
    iter(activities)
  except TypeError:
    raise TypeError('activities must be iterable')

  if isinstance(activities, (dict, str)):
    raise TypeError('activities may not be a dict or string')

  fg = FeedGenerator()
  fg.id(feed_url)
  assert feed_url
  fg.link(href=feed_url, rel='self')
  if home_page_url:
    fg.link(href=home_page_url, rel='alternate')
  # TODO: parse language from lang attribute:
  # https://github.com/microformats/mf2py/issues/150
  fg.language('en')
  fg.generator('granary', uri='https://granary.io/')

  hfeed = hfeed or {}
  actor = actor or {}
  image = (util.get_url(hfeed.get('properties', {}), 'photo') or
           util.get_url(actor, 'image'))
  if image:
    fg.image(image)

  props = hfeed.get('properties') or {}
  content = microformats2.get_text(util.get_first(props, 'content', ''))
  summary = util.get_first(props, 'summary', '')
  desc = content or summary or '-'
  fg.description(desc)  # required
  fg.title(title or util.ellipsize(desc))  # required

  latest = None
  feed_has_stream_enclosure = False
  for activity in activities:
    obj = activity

    inner_obj = as1.get_object(activity)
    if inner_obj and activity.get('verb', 'post') in ('create', 'post'):
      obj = inner_obj

    if as1.object_type(activity) == 'person':
      continue

    item = fg.add_entry(order='append')
    url = obj.get('url')
    id = obj.get('id') or url
    item.id(id)
    item.link(href=url)
    item.guid(url, permalink=True)

    # title (required)
    title = obj.get('title') or obj.get('displayName')
    if title:
      # strip HTML tags
      item.title(util.parse_html(title).get_text('').strip())

    content = microformats2.render_content(
      obj, include_location=True, render_attachments=True, render_image=True)
    if not content:
      content = obj.get('summary') or ''
    item.content(content, type='CDATA')

    categories = [
      {'term': t['displayName']} for t in obj.get('tags', [])
      if t.get('displayName') and
      t.get('verb') not in ('like', 'react', 'share') and
      as1.object_type(t) not in ('article', 'person', 'mention')]
    item.category(categories)

    as1_author = as1.get_object(obj, 'author')
    rss_author = {
      'name': (as1_author.get('displayName') or as1_author.get('username')
               or as1_author.get('url') or as1_author.get('id')),
      'uri': as1_author.get('url') or as1_author.get('id'),
    }
    if as1_author.get('email'):
      rss_author['email'] = as1_author['email']
    item.author(rss_author)

    published = obj.get('published') or obj.get('updated')
    if published and isinstance(published, str):
      try:
        dt = mf2util.parse_datetime(published)
        if not isinstance(dt, datetime):
          dt = datetime.combine(dt, time.min)
        if not dt.tzinfo:
          dt = dt.replace(tzinfo=timezone.utc)
        item.published(dt)
        if not latest or dt > latest:
          latest = dt
      except ValueError:  # bad datetime string
        pass

    item_has_stream_enclosure = False
    for att in as1.get_objects(obj, 'attachments'):
      stream = util.get_first(att, 'stream') or att
      if not stream:
        continue

      url = stream.get('url') or ''
      if not url:
        continue
      mime = mimetypes.guess_type(url, strict=False)[0] or ''
      if (as1.object_type(att) in ('audio', 'video') or
          mime and mime.split('/')[0] in ('audio', 'video')):
        if item_has_stream_enclosure:
          logger.info(f'Warning: item {id} already has an RSS enclosure, skipping additional enclosure {url}')
          continue

        item_has_stream_enclosure = feed_has_stream_enclosure = True
        item.enclosure(url=url, type=mime, length=str(stream.get('size', '')))
        item.load_extension('podcast')
        duration = stream.get('duration')
        if duration:
          item.podcast.itunes_duration(duration)

    # RSS items can only have one enclosure, and feedgen silently replaces
    # it, so only add an image enclosure if we didn't already add a stream
    # (audio/video) enclosure above, and only for the first image.
    if not item_has_stream_enclosure:
      for img in as1.get_objects(obj, 'image'):
        if url := img.get('url'):
          mime = img.get('mimeType') or mimetypes.guess_type(url, strict=False)[0] or ''
          length = img.get('size', 0)
          item.enclosure(url, type=mime, length=length)
          break

  if feed_has_stream_enclosure:
    fg.load_extension('podcast')
    fg.podcast.itunes_author(actor.get('displayName') or actor.get('username'))
    if summary:
      fg.podcast.itunes_summary(summary)
    fg.podcast.itunes_explicit('no')
    fg.podcast.itunes_block(False)
    name = rss_author.get('name')
    if name:
      fg.podcast.itunes_author(name)
    if image:
      fg.podcast.itunes_image(image)

  if latest:
    fg.lastBuildDate(latest)

  return fg.rss_str(pretty=True).decode('utf-8')


from_activities = from_as1
"""Deprecated! Use :meth:`from_as1` instead."""


def to_as1(rss):
  """Converts an RSS feed to ActivityStreams 1 activities.

  Args:
    rss (str): RSS document with top-level ``<rss>`` element

  Returns:
    list of dict: ActivityStreams activity
  """
  if isinstance(rss, str):
    # Already decoded (both real callers pass str), so the declared
    # encoding no longer applies. Strip it, otherwise feedparser and
    # ElementTree below reinterpret the text in the declared encoding:
    # multi-byte ones (GB2312, Shift_JIS, EUC-KR) garble or raise
    # ValueError, and eg ISO-8859-1 garbles accented characters.
    rss = re.sub(
      r'\A(\ufeff?<\?xml[^?>]*?)\s+encoding\s*=\s*(["\'])[^"\']*\2',
      r'\1', rss, count=1)
  parsed = feedparser.parse(rss)
  activities = []

  feed = parsed.get('feed', {})
  actor = {
    'displayName': feed.get('title'),
    'url': feed.get('link'),
    'summary': feed.get('info') or feed.get('description'),
    'image': [{'url': feed.get('image', {}).get('href') or feed.get('logo')}],
  }

  def iso_datetime(field):
    # check for existence because feedparser returns 'published' for 'updated'
    # when you [] or .get() it
    if field in entry:
      try:
        return dateutil.parser.parse(entry[field]).isoformat()
      except (TypeError, dateutil.parser.ParserError, OverflowError, ValueError):
        return None

  def as_int(val):
    return int(val) if util.is_int(val) else val

  # <content:encoded> holds the full body while <description> is often
  # just an excerpt (eg WordPress), so prefer it below. feedparser also
  # puts <media:description> alt text and <itunes:summary> in
  # entry.content, with no reliable marker distinguishing them (it
  # rewrites their type to text/html when the value looks like HTML).
  # So use the raw XML only to identify *which* entry.content value is
  # <content:encoded>, by matching plain text; the content itself
  # always comes from feedparser, which handles encodings and strips
  # script tags, event handlers, etc. If the XML doesn't parse, the
  # item count doesn't line up, or nothing matches, fall back to the
  # summary as before.
  def plain_text(html):
    soup = util.parse_html(html)
    for tag in soup(['script', 'style']):
      tag.decompose()
    return ' '.join(soup.get_text(separator=' ').split())

  entries = parsed.get('entries', [])
  content_encoded = [None] * len(entries)
  if isinstance(rss, (str, bytes)):
    data = rss.encode('utf-8') if isinstance(rss, str) else rss
    try:
      root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
      root = None
    if root is not None:
      items = [elem for elem in root.iter()
               if elem.tag.rpartition('}')[2] == 'item']
      if len(items) == len(entries):
        for i, (item, entry) in enumerate(zip(items, entries)):
          encoded = item.find(
            '{http://purl.org/rss/1.0/modules/content/}encoded')
          if encoded is None:
            continue
          raw = ''.join(
            [encoded.text or ''] +
            [ElementTree.tostring(child, encoding='unicode')
             for child in encoded])
          raw_text = plain_text(raw)
          if not raw_text:
            continue
          for candidate in entry.get('content', []):
            value = candidate.get('value')
            if value and plain_text(value) == raw_text:
              content_encoded[i] = value
              break

  for entry, encoded in zip(entries, content_encoded):
    id = entry.get('id')
    uri = entry.get('uri') or entry.get('link')
    attachments = []
    images = []

    for e in entry.get('enclosures', []):
      url = e.get('href')
      if url:
        mime = e.get('type') or mimetypes.guess_type(url, strict=False)[0] or ''
        type = mime.split('/')[0]
        if type in ('audio', 'video'):
          attachments.append({
            'stream': {
              'url': url,
              'size': as_int(e.get('length')),
              'duration': as_int(entry.get('itunes_duration')),
            },
            'objectType': type,
          })
        elif type == 'image':
          images.append({
            'url': url,
            'mimeType': mime,
          })

    detail = entry.get('author_detail', {})
    author = util.trim_nulls({
      'displayName': detail.get('name') or entry.get('author'),
      'url': detail.get('href'),
      'email': detail.get('email'),
    })
    if not author:
      author = actor

    object_type = 'note'
    # Prefer <content:encoded> (see above). Empty markup like <p></p>
    # never matches above, so it can't win over real text.
    if encoded:
      content = encoded
    else:
      content = (entry.get('summary')
                 or entry.get('content', [{}])[0].get('value')
                 or entry.get('description'))
    title = entry.get('title')
    if content and title:
      # A title (truncated with an ellipsis, or exact) that's a prefix
      # of the content means this is a note, not an article. Compare
      # whitespace-normalized text on both sides: titles can contain
      # double spaces or newlines, and HTML content can have paragraph
      # or line breaks inside the title's span. Plain text content is
      # compared as-is so a '<' in the title still matches; HTML
      # content is compared by its plain text. The one exception is an
      # article whose HTML body starts with its title as a heading,
      # eg <h1>My title</h1><p>..., which keeps its title.
      def normalize(text):
        return ' '.join(text.split())

      title_text = normalize(title.removesuffix('…').removesuffix('...'))
      starts_with_heading = False
      if content.lstrip().startswith('<'):
        soup = util.parse_html(content)
        for tag in soup(['script', 'style']):
          tag.decompose()
        plain = normalize(soup.get_text(separator=' '))
        elem = soup.find(True)
        while elem is not None and elem.name in (
            'html', 'body', 'main', 'article', 'section', 'div'):
          elem = next((child for child in elem.find_all(True, recursive=False)
                       if child.name != 'head'), None)
        if elem is not None and elem.name in (
            'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
          before = ''.join(
            s for s in elem.previous_elements if isinstance(s, str))
          starts_with_heading = (
            normalize(elem.get_text(separator=' ')) == title_text
            and not before.strip() and plain != title_text)
      else:
        plain = normalize(content)
      if title_text and plain.startswith(title_text) \
          and not starts_with_heading:
        title = None
      else:
        object_type = 'article'

    for media, alt in zip_longest(util.get_list(entry, 'media_content'),
                                  util.get_list(entry, 'content'),
                                  fillvalue={}):
      if url := media.get('url'):
        filesize = media.get('filesize')
        images.append({
          'url': url,
          'mimeType': media.get('type'),
          'length': int(filesize) if util.is_int(filesize) else None,
          'displayName': alt.get('value'),
        })

    activity = {
      'objectType': 'activity',
      'verb': 'post',
      'id': id,
      'url': uri,
      'actor': author,
      'object': {
        'objectType': object_type,
        'id': id or uri,
        'url': uri,
        'displayName': title,
        'content': content,
        'published': iso_datetime('published'),
        'updated': iso_datetime('updated'),
        'author': author,
        'image': images,
        'tags': [{'displayName': tag.get('term')} for tag in entry.get('tags', [])],
        'attachments': attachments,
        'stream': [a['stream'] for a in attachments],
      },
    }
    as1.add_tags_for_html_content_links(activity)
    activities.append(Source.postprocess_activity(activity))

  return util.trim_nulls(activities)


to_activities = to_as1
"""Deprecated! Use :meth:`to_as1` instead."""
