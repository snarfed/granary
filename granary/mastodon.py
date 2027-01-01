"""Mastodon source class.

Mastodon is an ActivityPub implementation, but it also has a REST + OAuth 2 API
independent of AP. This class handles that API. API docs:
https://docs.joinmastodon.org/api/

May also be used for services with Mastodon-compatible APIs, eg Pleroma:
https://docs-develop.pleroma.social/backend/API/differences_in_mastoapi_responses/
"""
import itertools
import logging
import re
import time
from urllib.parse import quote, unquote, urljoin

from markupsafe import Markup
from requests import HTTPError, JSONDecodeError, RequestException, Timeout
from webutil import util
from webutil.util import json_dumps, json_loads

from . import as1, as2, source

logger = logging.getLogger(__name__)

API_ACCOUNT = '/api/v1/accounts/%s'
API_ACCOUNT_STATUSES = '/api/v1/accounts/%s/statuses'
API_BLOCKS = '/api/v1/blocks?limit=100'
API_CONTEXT = '/api/v1/statuses/%s/context'
API_FAVORITE = '/api/v1/statuses/%s/favourite'
API_FAVORITED_BY = '/api/v1/statuses/%s/favourited_by'
API_FOLLOW = '/api/v1/accounts/%s/follow'
API_FOLLOWERS = '/api/v1/accounts/%s/followers?limit=80'
API_FOLLOWING = '/api/v1/accounts/%s/following?limit=80'
API_MEDIA = '/api/v2/media'
API_MEDIA_STATUS = '/api/v1/media/%s'
API_NOTIFICATIONS = '/api/v1/notifications'
API_REBLOG = '/api/v1/statuses/%s/reblog'
API_REBLOGGED_BY = '/api/v1/statuses/%s/reblogged_by'
API_SEARCH = '/api/v2/search'
API_STATUS = '/api/v1/statuses/%s'
API_STATUSES = '/api/v1/statuses'
API_TIMELINE = '/api/v1/timelines/home'
API_VERIFY_CREDENTIALS = '/api/v1/accounts/verify_credentials'

# https://docs.joinmastodon.org/user/posting/#text
DEFAULT_TRUNCATE_TEXT_LENGTH = 500

# https://docs.joinmastodon.org/methods/statuses/media/
MAX_ALT_LENGTH = 420

MAX_FOLLOWING = 10000

# maps Mastodon media attachment type to AS1 objectType
# https://docs.joinmastodon.org/entities/attachment/#type
MEDIA_TYPES = {
  'image': 'image',
  'video': 'video',
  'gifv': 'video',
  'unknown': None,
}
# maps AS1 objectType to Mastodon media attachment type
AS1_TO_MEDIA_TYPES = {as1: masto for masto, as1 in MEDIA_TYPES.items()}

# Not documented, but here's the Mastodon commit that added this limit:
# https://github.com/tootsuite/mastodon/commit/5f511324b6#diff-11783d64d04391768226f7d45a610898R40
MAX_MEDIA = 4

# how long to wait before each check on whether uploaded media has finished
# processing, in seconds. adds up to 60s
MEDIA_POLL_DELAYS = (0, 1, 2, 3, 4, 5, 5, 10, 10, 10, 10)

# Pixelfed returns this as media's blurhash until it generates the real one
# https://github.com/pixelfed/pixelfed/blob/e8ee67394375d716f7f88afe00fbe5c623d9ac8e/app/Transformer/Api/MediaTransformer.php
PIXELFED_PLACEHOLDER_BLURHASH = 'U4Rfzst8?bt7ogayj[j[~pfQ9Goe%Mj[WBay'

sleep_fn = time.sleep

# copied from Mastodon's source on 2019-10-21, then revised the lookbehind
# https://github.com/tootsuite/mastodon/blob/6bee7b820dcde6d487e93b8699d4aab3e49bedc4/app/models/account.rb#L52-L53
USERNAME_RE = re.compile(r'[a-z0-9_]+([a-z0-9_\.-]+[a-z0-9_]+)?', re.IGNORECASE)
MENTION_RE  = re.compile(r'(?<![\/\w])@((' + USERNAME_RE.pattern +
                         r')(?:@[a-z0-9\.\-]+[a-z0-9]+)?)', re.IGNORECASE)


def encode_id(id):
  """Encodes an AS1 id for use as a Mastodon API ``Account``/``Status`` id.

  Mastodon's own ids are numeric, but ours are AS1 ids, ie URIs, so they need
  encoding to be usable in URL paths.

  This is percent-encoding with ``~`` as the escape character instead of ``%``,
  eg ``https://snarfed.org/a_b`` becomes ``https~3A~2F~2Fsnarfed.org~2Fa_b``.

  We don't use plain URL-encoding because clients routinely round trip ids
  through their own URLs, which decodes them an unpredictable number of times.
  eg Phanpy puts the id in a ``/s/:id`` route, then hands React Router's decoded
  value back to the API, while eg ``toot`` passes ids through untouched. Encoded
  ids here contain no ``%`` or ``/``, so URL-decoding one is a noop, and any
  number of decoding passes leaves it unchanged.

  ``~`` is unreserved in :rfc:`3986#section-2.3`, so nothing along the way
  escapes it either. Literal ``~`` in the input is encoded as ``~7E``.
  """
  # quote leaves ~ alone since it's unreserved, so escape it first, while % is
  # still unambiguously an escape marker
  return quote(id, safe='').replace('~', '%7E').replace('%', '~')


def decode_id(id):
  """Decodes an id encoded by :func:`encode_id`.

  Also tolerates ids that a client has URL-encoded on top of our encoding.
  """
  return unquote(unquote(id).replace('~', '%'))


def from_as1(obj):
  """Converts an AS1 actor, note, or article to a Mastodon API Account or Status.

  Mastodon API docs:
  * ``Account``: https://docs.joinmastodon.org/entities/Account/
  * ``Status``:https://docs.joinmastodon.org/entities/Status/

  Args:
    obj (dict): AS1 object or activity

  Returns:
    dict: ``Account`` or ``Status``, or empty if ``objectType`` is missing or
    unsupported
  """
  if not obj:
    return None

  type = as1.object_type(obj)

  if type in as1.ACTOR_TYPES:
    id = obj.get('id') or ''
    if acct := as2.address(obj):
      acct = acct.removeprefix('@')
    avatar = util.get_url(obj, 'image')

    header = ''
    for img in as1.get_objects(obj, 'image'):
      if as1.object_type(img) == 'featured' and (url := img.get('url')):
        header = url
        break

    # https://docs.joinmastodon.org/entities/Account/
    return {
      'id': encode_id(id),
      'uri': id,
      'username': obj.get('username') or '',
      'acct': acct,
      'display_name': obj.get('displayName') or obj.get('username') or '',
      'locked': False,
      'bot': type in as1.BOT_TYPES,
      'created_at': obj.get('published'),
      'note': obj.get('summary') or obj.get('description') or '',
      'url': as1.get_url(obj),
      'avatar': avatar,
      'avatar_static': avatar,
      'header': header,
      'header_static': header,
      'followers_count': as1.get_object(obj, 'followers').get('totalItems') or 0,
      'following_count': as1.get_object(obj, 'following').get('totalItems') or 0,
      'statuses_count': 0,
    }

  elif type in as1.POST_TYPES or type == 'share':
    id = obj.get('id') or ''
    actor = as1.get_object(obj, 'author') or as1.get_object(obj, 'actor')
    hydrated_actor = set(actor.keys()) >= set(['id'])
    if actor:
      actor.setdefault('objectType', 'person')

    # https://docs.joinmastodon.org/entities/Status/
    status = {
      'id': encode_id(id),
      'uri': id,
      'url': as1.get_url(obj),
      'account': from_as1(actor),
      'created_at': obj.get('published'),
      'content': '',
      # TODO
      'visibility': 'public',
      'sensitive': False,
      'spoiler_text': '',
      'language': None,
      'in_reply_to_id': None,
      'in_reply_to_account_id': None,
      'media_attachments': [],
      'mentions': [],
      'tags': [],
      'emojis': [],
      'reblogs_count': 0,
      'favourites_count': 0,
      'replies_count': 0,
      'reblog': None,
      'quote': None,
    }

    if hydrated_actor:
      status['pinned'] = id in as1.get_ids(as1.get_object(actor, 'featured'), 'items')

    sensitive = obj.get('sensitive')
    if sensitive is not None:
      status['sensitive'] = sensitive

    if type == 'share':
      orig = as1.get_object(obj, 'object')
      orig.setdefault('objectType', 'note')
      return {
        **status,
        'reblog': from_as1(orig),
      }

    for tag in as1.get_objects(obj, 'tags'):
      tag_type = as1.object_type(tag)
      if tag_type in as1.ACTOR_TYPES or tag_type == 'mention':
        acct = (tag.get('displayName') or '').removeprefix('@')
        status['mentions'].append({
          'id': encode_id(tag['id']) if tag.get('id') else None,
          'username': acct.split('@')[0],
          'acct': acct,
          'url': tag.get('url'),
        })
      elif as1.object_type(tag) == 'hashtag':
        status['tags'].append({
          'name': (tag.get('displayName') or '').lstrip('#'),
          'url': tag.get('url'),
        })

    # images and videos
    # https://docs.joinmastodon.org/entities/MediaAttachment/
    images = as1.get_objects(obj, 'image', copy=True)
    for img in images:
      img['objectType'] = 'image'

    for att in images + as1.get_objects(obj, 'attachments'):
      media_type = AS1_TO_MEDIA_TYPES.get(as1.object_type(att))
      if not media_type:
        continue

      stream = util.get_url(att, 'stream')
      image = util.get_url(att, 'image')
      if not image and media_type == 'image':
        image = att.get('url') or att.get('id')

      url = stream or image or ''
      if url in [existing['url'] for existing in status['media_attachments']]:
        continue

      attachment = {
        'id': url,
        'url': url,
        'type': media_type,
        'preview_url': image or '',
        'description': att.get('displayName') or '',
      }

      if (width := att.get('width')) and (height := att.get('height')):
        attachment['meta'] = {
          'original': {
            'width': width,
            'height': height,
            'size': f'{width}x{height}',
            'aspect': width / height,
          },
        }

      status['media_attachments'].append(attachment)

    if quoted := as1.quoted_posts(obj):
      # shallow quote
      # https://docs.joinmastodon.org/entities/ShallowQuote/
      #
      # callers with access to the quoted post can replace this
      # with a full Quote
      # https://docs.joinmastodon.org/entities/Quote/
      status['quote'] = {
        'state': 'accepted',
        'quoted_status_id': encode_id(quoted[0]),
      }

    # (we steal contentMap from AS2, it's not officially part of AS1)
    if content_map := obj.get('contentMap'):
      for lang, lang_content in content_map.items():
        if lang_content == obj.get('content'):
          status['language'] = lang
          break

    as2_obj = as2.from_as1(obj)
    as2.render_content(as2_obj)

    in_reply_to_id = as1.get_id(obj, 'inReplyTo')
    in_reply_to_account_id = as1.get_owner(as1.get_object(obj, 'inReplyTo'))
    return {
      **status,
      'content': as2_obj.get('content') or '',
      'spoiler_text': obj.get('summary') or '',
      'in_reply_to_id': encode_id(in_reply_to_id) if in_reply_to_id else None,
      'in_reply_to_account_id':
        encode_id(in_reply_to_account_id) if in_reply_to_account_id else None,
    }

  return {}


class Mastodon(source.Source):
  """Mastodon source class. See file docstring and Source class for details.

  Attributes:
    instance (str): base URL of Mastodon instance, eg ``https://mastodon.social/``
    user_id (int): optional, current user's id (not username!) on this instance
    access_token (str): optional, OAuth access token
    requests_kwargs (dict): passed to :func:`requests.get`/:func:`requests.post`
  """
  DOMAIN = 'N/A'
  BASE_URL = 'N/A'
  NAME = 'Mastodon'
  TYPE_LABELS = {
    'post': 'toot',
    'comment': 'reply',
    'repost': 'boost',
    'like': 'favorite',
  }

  # TRUNCATE_TEXT_LENGTH is set in the constructor
  TRUNCATE_URL_LENGTH = 23

  def __init__(self, instance, access_token, user_id=None,
               truncate_text_length=None, **requests_kwargs):
    """Constructor.

    If ``user_id`` is not provided, it will be fetched via the API.

    Args:
      instance (str): base URL of Mastodon instance, eg https://mastodon.social/
      user_id: (str or int): optional, current user's id (not username!) on
        this instance
      access_token (str): OAuth access token
      truncate_text_length (int): optional character limit for toots, overrides
        the default of 500
      requests_kwargs (dict): passed to :func:`requests.get`/:func:`requests.post`
    """
    assert instance
    self.instance = self.BASE_URL = instance
    assert access_token
    self.access_token = access_token
    self.requests_kwargs = requests_kwargs
    self.TRUNCATE_TEXT_LENGTH = (
      truncate_text_length if truncate_text_length is not None
      else DEFAULT_TRUNCATE_TEXT_LENGTH)
    self.DOMAIN = util.domain_from_link(instance)

    if user_id:
      self.user_id = user_id
    else:
      creds = self._get(API_VERIFY_CREDENTIALS)
      self.user_id = creds['id']

  def user_url(self, username):
    return urljoin(self.instance, '@' + username)

  def _get(self, *args, **kwargs):
    return self._api(util.requests_get, *args, **kwargs)

  def _post(self, *args, **kwargs):
    return self._api(util.requests_post, *args, **kwargs)

  def _delete(self, *args, **kwargs):
    return self._api(util.requests_delete, *args, **kwargs)

  def _api(self, fn, path, return_json=True, *args, **kwargs):
    headers = kwargs.setdefault('headers', {})
    headers['Authorization'] = 'Bearer ' + self.access_token

    url = urljoin(self.instance, path)
    kwargs = {**self.requests_kwargs, **kwargs}
    resp = fn(url, *args, **kwargs)
    try:
      resp.raise_for_status()
    except BaseException as e:
      util.interpret_http_exception(e)
      raise

    if not return_json:
      return resp

    if fn == util.requests_delete:
      return {}

    if (type := util.content_type(resp)) != 'application/json':
      # Truth Social returns text/plain;charset=UTF-8
      logging.warning(f"Content-Type {type} is not application/json!")

    try:
      body = resp.json()
    except JSONDecodeError as e:
      resp.status_code = 502
      raise HTTPError(e, response=resp)

    if isinstance(body, dict) and body.get('error'):
      code = body['error'].get('code') or ''
      resp.status_code = 401 if code == 'AUTHENTICATION_FAILED' else 400
      raise HTTPError(None, str(body['error']), response=resp)

    return body

  @classmethod
  def embed_post(cls, obj):
    """Returns the HTML for embedding a toot.

    https://docs.joinmastodon.org/methods/oembed/

    Args:
      obj (dict): AS1 object with at least url, and optionally also content.

    Returns:
      markupsafe.Markup: HTML
    """
    return Markup("""
  <script src="{script}" async="async"></script>
  <br>
  <iframe src="{url}/embed" class="{name}-embed shadow"
          style="max-width: 100%; border: 0" width="400"
          allowfullscreen="allowfullscreen">
  </iframe>
  """).format(script=urljoin(obj['url'], '/embed.js'), url=obj['url'],
              name=cls.NAME.lower())

  def get_activities_response(self, user_id=None, group_id=None, app_id=None,
                              activity_id=None, fetch_replies=False,
                              fetch_likes=False, fetch_shares=False,
                              include_shares=True, fetch_events=False,
                              fetch_mentions=False, search_query=None,
                              start_index=0, count=0, cache=None, **kwargs):
    """Fetches toots and converts them to ActivityStreams activities.

    See :meth:`Source.get_activities_response` for details.
    """
    if user_id and group_id in (source.FRIENDS, source.ALL):
      raise ValueError(f"{self.NAME} doesn't support group_id {group_id} with user_id")

    if not user_id:
      user_id = self.user_id
    if fetch_events:
      raise NotImplementedError()

    params = {}
    if count:
      params['limit'] = count + start_index

    if activity_id:
      statuses = [self._get(API_STATUS % activity_id)]
    elif group_id in (None, source.FRIENDS):
      statuses = self._get(API_TIMELINE, params=params)
    elif group_id == source.SEARCH:
      if not search_query:
        raise ValueError('search requires search_query parameter')
      statuses = self._get(API_SEARCH, params={
        'q': search_query,
        'resolve': True,
        'offset': start_index,
        **params,
      }).get('statuses', [])
    else:  # eg group_id SELF
      statuses = self._get(API_ACCOUNT_STATUSES % user_id, params=params)

    activities = []
    activities_by_id = {}
    threads = []  # for as1.merge_thread_replies

    if cache is None:
      # for convenience, throwaway object just for this method
      cache = {}

    # fetch extras if necessary
    for status in statuses[start_index:]:
      if not include_shares and status.get('reblog'):
        continue
      activity = self.postprocess_activity(self.status_to_as1_activity(status))
      activities.append(activity)

      id = status.get('id')
      if not id:
        continue

      activities_by_id[activity['id']] = activity
      obj = activity['object']
      count = status.get('replies_count')
      if fetch_replies and count and count != cache.get('AMRE ' + id):
        context = self._get(API_CONTEXT % id)
        ancestors, replies = [
          [self.status_to_as1_activity(s) for s in context.get(field, [])]
          for field in ('ancestors', 'descendants')]
        obj['replies'] = {'items': replies}
        threads.append((ancestors, [self.status_to_as1_activity(status)] + replies))
        cache['AMRE ' + id] = count

      tags = obj.setdefault('tags', [])
      count = status.get('favourites_count')
      if fetch_likes and count and count != cache.get('AMF ' + id):
        likers = self._get(API_FAVORITED_BY % id)
        tags.extend(self._make_like(status, l) for l in likers)
        cache['AMF ' + id] = count

      count = status.get('reblogs_count')
      if fetch_shares and count and count != cache.get('AMRB ' + id):
        sharers = self._get(API_REBLOGGED_BY % id)
        tags.extend(self._make_share(status, s) for s in sharers)
        cache['AMRB ' + id] = count

    # replies_count only includes direct replies, so when a reply gets a new
    # reply, the posts above it in the thread look unchanged. add it to them here.
    as1.merge_thread_replies(activities_by_id, threads)

    if fetch_mentions:
      # https://docs.joinmastodon.org/methods/notifications/
      # use array notation for the query parameter for compatibility w/Pleroma
      # https://docs-develop.pleroma.social/backend/development/API/differences_in_mastoapi_responses/#get-apiv1notifications
      notifs = self._get(API_NOTIFICATIONS, params={
        'exclude_types[]': ['follow', 'favourite', 'reblog'],
      })
      activities.extend(self.status_to_as1_activity(n['status']) for n in notifs
                        if n.get('status') and n.get('type') == 'mention')

    resp = self.make_activities_base_response(util.trim_nulls(activities))
    return resp

  def get_actor(self, user_id=None):
    """Fetches and returns an account.

    Args:
      user_id (str): defaults to current account

    Returns:
      dict: ActivityStreams actor object
    """
    if user_id is None:
      user_id = self.user_id
    return self.to_as1_actor(self._get(API_ACCOUNT % user_id))

  def get_comment(self, comment_id, **kwargs):
    """Fetches and returns a comment.

    Args:
      comment_id (str): status id
      kwargs: unused

    Returns:
      dict: ActivityStreams object

    Raises:
      ValueError: if comment_id is invalid
    """
    return self.status_to_object(self._get(API_STATUS % comment_id))

  def status_to_as1_activity(self, status):
    """Converts a status to an activity.

    Args:
      status (dict): a decoded JSON status

    Returns:
      dict: ActivityStreams activity
    """
    obj = self.status_to_object(status)
    activity = {
      'verb': 'post',
      'published': obj.get('published'),
      'id': obj.get('id'),
      'numeric_id': obj.get('numeric_id'),
      'url': obj.get('url'),
      'actor': obj.get('author'),
      'object': obj,
      'context': {'inReplyTo': obj.get('inReplyTo')},
    }

    reblogged = status.get('reblog')
    if reblogged:
      activity.update({
        'objectType': 'activity',
        'verb': 'share',
        'object': self.status_to_object(reblogged),
      })

    app = status.get('application')
    if app:
      activity['generator'] = {
        'displayName': app.get('name'),
        'url': app.get('website'),
      }

    return self.postprocess_activity(activity)

  status_to_activity = status_to_as1_activity
  """Deprecated! Use :func:`status_to_as1_activity` instead."""

  def status_to_as1_object(self, status):
    """Converts a status to an object.

    Args:
      status (dict): a decoded JSON status

    Returns:
      dict: ActivityStreams object
    """
    id = status.get('id')
    if not id:
      return {}

    obj = {
      'objectType': 'note',
      'id': status.get('uri') or self.tag_uri(id),
      'numeric_id': status.get('id'),
      'url': status.get('url'),
      'published': status.get('created_at'),
      'author': self.to_as1_actor(status.get('account') or {}),
      'attachments': [],
    }

    reblog = status.get('reblog')
    base_status = reblog or status

    # media! into attachments
    # https://docs.joinmastodon.org/entities/MediaAttachment/
    for media in status.get('media_attachments', []):
      type = media.get('type')
      desc = media.get('description')
      att = {
        'numeric_id': media.get('id'),
        'objectType': MEDIA_TYPES.get(type),
        'displayName': desc,
      }
      url = media.get('remote_url') or media.get('url')
      if type == 'image':
        att['image'] = {
          'url': url,
          'displayName': desc,
        }
      elif type in ('gifv', 'video'):
        att.update({
          'stream': {'url': url},
          'image': {'url': media.get('preview_url')},
        })
      obj['attachments'].append(att)

    if obj['attachments']:
      first = obj['attachments'][0]
      if first['objectType'] == 'video':
        obj['stream'] = first.get('stream')
      else:
        obj['image'] = first.get('image')

    # tags
    obj['tags'] = [{
      'objectType': 'person',
      # no uri in Mastodon API `mentions` objects, so construct the actor id manually
      'id': (t.get('url') or '').replace('/@', '/users/') or self.tag_uri(t.get('id')),
      'url': t.get('url'),
      'displayName': t.get('username'),
    } for t in status.get('mentions', [])] + [{
      'objectType': 'hashtag',
      'url': t.get('url'),
      'displayName': t.get('name'),
    } for t in status.get('tags', [])]

    card = status.get('card')
    if card:
      obj['tags'].append({
        'objectType': 'article',
        'url': card.get('url'),
        'displayName': card.get('title'),
        'content': card.get('description'),
        'image': {'url': card.get('image')},
      })

    # content: insert images for custom emoji
    # https://docs.joinmastodon.org/entities/emoji/
    content = base_status.get('content') or ''
    for emoji in base_status.get('emojis', []):
      shortcode = emoji.get('shortcode')
      url = emoji.get('url')
      if shortcode and url:
        content = re.sub(
          r'(^|[^\w]):%s:([^\w]|$)' % shortcode,
          r'\1<img alt="%s" src="%s" style="height: 1em">\2' % (shortcode, url),
          content)

    # content: add 'Boosted @username:' prefix for reblogs
    if reblog and reblog.get('content'):
      reblog_account = reblog.get('account')
      content = f"Boosted <a href=\"{reblog_account.get('url')}\">@{reblog_account.get('username')}</a>: " + content

    obj['content'] = content

    # inReplyTo
    reply_to_id = status.get('in_reply_to_id')
    if reply_to_id:
      obj['inReplyTo'] = [{
        # TODO: ideally this should be the AS2 object id, not a tag URI, but
        # in_reply_to_id is this instance's id for it, not necessarily its source
        # instance's id, which we'd need to fetch via the API
        'id': self.tag_uri(reply_to_id),
        # Mastodon's in_reply_to_id is str, Pixelfed's is int.
        'url': urljoin(self.instance, '/web/statuses/' + str(reply_to_id)),
      }]

    # to (ie visibility)
    visibility = status.get('visibility')
    if visibility:
      obj['to'] = [{
        'objectType': 'group',
        'alias': '@' + visibility,
      }]

    return self.postprocess_object(obj)

  status_to_object = status_to_as1_object
  """Deprecated! Use :func:`status_to_as1_object` instead."""

  def to_as1_actor(self, account):
    """Converts a Mastodon account to an AS1 actor.

    Args:
      account (dict): Mastodon account

    Returns:
      dict: AS1 actor
    """
    domain = self.DOMAIN
    username = account.get('username')

    # parse acct. it's just username for local accounts but fully qualified
    # address for remote accounts, eg user@host.com.
    acct = account.get('acct') or ''
    split = acct.split('@')
    if len(split) in (2, 3):
      acct_username, acct_domain = split[-2:]
      if acct_domain:
        domain = acct_domain
      if not username:
        username = acct[-2]
      elif acct_username and username != acct_username:
        raise ValueError(f'username {username} and acct {acct} conflict!')

    if not username:
      return {}

    url = account.get('url')
    # mastodon's 'Web site' fields are HTML links, so extract their URLs
    web_sites = sum((util.extract_links(f.get('value'))
                     for f in (account.get('fields') or [])), [])

    # account.created_at is string ISO8601 in Mastodon, int timestamp in Pixelfed
    published = account.get('created_at')
    if util.is_int(published) or util.is_float(published):
      published = util.maybe_timestamp_to_iso8601(published)

    ret = {
      'objectType': 'person',
      'id': self.actor_id(account) or util.tag_uri(domain, username),
      'numeric_id': account.get('id'),
      'username': username,
      'displayName': account.get('display_name') or acct or username,
      'url': url,
      'urls': [{'value': u} for u in [url] + web_sites],
      'image': {'url': account.get('avatar')},
      'published': published,
      'description': account.get('note'),
    }

    if followers := account.get('followers_count'):
      ret['followers'] = {'totalItems': followers}
    if follows := account.get('following_count'):
      ret['following'] = {'totalItems': follows}

    return util.trim_nulls(ret)

  def actor_id(self, user):
    """Returns the ActivityPub actor id for an API user object.

    In Mastodon, the AP actor id is in the ``uri`` field.

    Unfortunately, it's much more complicated in some other Mastodon API
    implementations, eg Pixelfed:
    https://github.com/pixelfed/pixelfed/discussions/6182

    Args:
      user (dict): user API object: https://docs.joinmastodon.org/methods/accounts/#get

    Returns:
      str or None
    """
    return user.get('uri')

  def _make_like(self, status, account):
    return self._make_like_or_share(status, account, 'like')

  def _make_share(self, status, account):
    return self._make_like_or_share(status, account, 'share')

  def _make_like_or_share(self, status, account, verb):
    """Generates and returns a ActivityStreams like object.

    Args:
      status (dict): Mastodon status
      account (dict): Mastodon account
      verb (str): ``like`` or ``share``

    Returns:
      dict: AS1 like activity
    """
    assert verb in ('like', 'share')
    label = 'favorited' if verb == 'like' else 'reblogged'
    url = status.get('url')
    account_id = account.get('id')

    return {
      'id': self.tag_uri(f"{status.get('id')}_{label}_by_{account_id}"),
      'url': f'{url}#{label}-by-{account_id}',
      'objectType': 'activity',
      'verb': verb,
      'object': {'url': url},
      'author': self.to_as1_actor(account),
    }

  def create(self, obj, include_link=source.OMIT_LINK, ignore_formatting=False,
             media_ids=None, **kwargs):
    """Creates a status (aka toot), reply, boost (aka reblog), or favorite.

    https://docs.joinmastodon.org/methods/statuses/

    Statuses' visibility is based on ``obj``'s audience, ie ``to`` and ``cc``:

    * none or ``@public``: the user's default visibility
    * ``@unlisted``: ``unlisted``
    * ``@private``: ``direct``, ie a self-DM. (Mastodon's ``private`` visibility is
      followers only.)

    Args:
      obj: ActivityStreams object
      include_link (str)
      ignore_formatting (bool)
      media_ids (dict): optional mapping from str image, video, or audio URL in
        ``obj`` to str Mastodon media id for media that has already been uploaded
        to the user's instance. These URLs aren't fetched or uploaded again.

    Raises:
      NotImplementedError: for statuses with other non-public audiences, eg
        followers only, and ``@private`` statuses with mention tags, since Mastodon
        would deliver them to the mentioned users

    Returns:
      CreationResult: whose content will be a dict with ``id``, ``url``, and
      ``type`` keys (all optional) for the newly created object (or None)
    """
    return self._create(obj, preview=False, include_link=include_link,
                        ignore_formatting=ignore_formatting, media_ids=media_ids)

  def preview_create(self, obj, include_link=source.OMIT_LINK,
                     ignore_formatting=False):
    """Preview creating a status (aka toot), reply, boost (aka reblog), or favorite.

    https://docs.joinmastodon.org/methods/statuses/

    Args:
      obj: ActivityStreams object
      include_link (str)
      ignore_formatting (bool)

    Returns:
      CreationResult: content will be a str HTML snippet or None
    """
    return self._create(obj, preview=True, include_link=include_link,
                        ignore_formatting=ignore_formatting)

  def _create(self, obj, preview=None, include_link=source.OMIT_LINK,
              ignore_formatting=False, media_ids=None):
    """Creates or previews a status (aka toot), reply, boost (aka reblog), or favorite.

    https://docs.joinmastodon.org/methods/statuses/

    Based on :meth:`Twitter._create`.

    Args:
      obj: ActivityStreams object
      preview: bool
      include_link: str
      ignore_formatting: bool
      media_ids: dict, see :meth:`create`

    Returns:
      CreationResult. If preview is True, the content will be an HTML snippet.
      If False, it will be a dict with ``id`` and ``url`` keys for the newly
      created object.
    """
    assert preview in (False, True)
    type = util.get_first(obj, 'objectType')
    verb = obj.get('verb')

    base_obj = self.base_object(obj)
    base_id = base_obj.get('id')
    base_url = base_obj.get('url')

    is_reply = type == 'comment' or obj.get('inReplyTo')
    is_rsvp = (verb and verb.startswith('rsvp-')) or verb == 'invite'
    atts = obj.get('attachments', [])
    images = util.dedupe_urls(util.get_list(obj, 'image') +
                              [a for a in atts if as1.object_type(a) == 'image'])
    video_audio = util.dedupe_urls(
      [obj] + [a for a in atts if as1.object_type(a) in ('video', 'audio')],
      key='stream')
    has_media = (images or video_audio) and (type in ('note', 'article') or is_reply)

    # prefer displayName over content for articles
    #
    # TODO: handle activities as well as objects? ie pull out ['object'] here if
    # necessary?
    prefer_content = type == 'note' or (base_url and is_reply)
    preview_description = ''
    content = self._content_for_create(
      obj, ignore_formatting=ignore_formatting, prefer_name=not prefer_content)

    if not content:
      if type == 'activity' and not is_rsvp:
        content = verb
      elif has_media:
        content = ''
      else:
        return source.creation_result(
          abort=False,  # keep looking for things to publish,
          error_plain='No content text found.',
          error_html='No content text found.')

    # truncate and ellipsize content if necessary
    # TODO: don't count domains in remote mentions.
    # https://docs.joinmastodon.org/user/posting/#text
    content = self.truncate(content, obj.get('url'), include_link, type)

    # linkify user mentions
    def linkify_mention(match):
      split = match.group(1).split('@')
      username = split[0]
      instance = ('https://' + split[1]) if len(split) > 1 else self.instance
      url = urljoin(instance, '/@' + username)
      return f'<a href="{url}">@{username}</a>'

    # linkify (defaults to twitter's behavior)
    preview_content = util.linkify(content, pretty=True, skip_bare_cc_tlds=True)
    preview_content = MENTION_RE.sub(linkify_mention, preview_content)
    tags_url = urljoin(self.instance, '/tags')
    # if we ever need to revise this hashtag regexp, we could use Mastodon's:
    # https://github.com/tootsuite/mastodon/blob/915f3712ae7ae44c0cbe50c9694c25e3ee87a540/app/models/tag.rb#L28-L30
    # MENTION_RE and HASHTAG_RE only match safe characters, so this is safe HTML
    preview_content = Markup(as1.HASHTAG_RE.sub(
      r'\1<a href="%s/\2">#\2</a>' % tags_url, preview_content))

    post_label = f"{self.NAME} {self.TYPE_LABELS['post']}"

    # switch on activity type
    if type == 'activity' and verb in ('like', 'favorite'):
      if not base_url:
        return source.creation_result(
          abort=True,
          error_plain=f"Could not find a {post_label} to {self.TYPE_LABELS['like']}.",
          error_html=Markup('Could not find a {post} to <a href="http://indiewebcamp.com/like">{like}</a>. Check that your post has the right <a href="http://indiewebcamp.com/like">u-like-of link</a>.').format(
            post=post_label, like=self.TYPE_LABELS['like']))

      if preview:
        preview_description += Markup('<span class="verb">{verb}</span> <a href="{url}">this {post}</a>: {embed}').format(
          verb=self.TYPE_LABELS['like'], url=base_url, post=self.TYPE_LABELS['post'],
          embed=self.embed_post(base_obj))
        return source.creation_result(description=preview_description)
      else:
        resp = self._post(API_FAVORITE % base_id)
        resp['url'] += f'#favorited-by-{self.user_id}'
        resp['type'] = 'like'

    elif type == 'activity' and verb == 'share':
      if not base_url:
        return source.creation_result(
          abort=True,
          error_plain=f"Could not find a {post_label} to {self.TYPE_LABELS['repost']}.",
          error_html=Markup('Could not find a {post} to <a href="http://indiewebcamp.com/repost">{repost}</a>. Check that your post has the right <a href="http://indiewebcamp.com/repost">repost-of</a> link.').format(
            post=post_label, repost=self.TYPE_LABELS['repost']))

      if preview:
          preview_description += Markup('<span class="verb">{verb}</span> <a href="{url}">this {post}</a>: {embed}').format(
            verb=self.TYPE_LABELS['repost'], url=base_url, post=self.TYPE_LABELS['post'],
            embed=self.embed_post(base_obj))
          return source.creation_result(description=preview_description)
      else:
        resp = self._post(API_REBLOG % base_id)
        resp['type'] = 'repost'

    elif (type in ('note', 'article') or is_reply or is_rsvp or
          (type == 'activity' and verb == 'post')):  # probably a bookmark
      data = {'status': content}

      # is_public ignores post activities' own to and cc, so check them here too
      aliases = [val.get('alias') for o in (obj, as1.get_object(obj))
                 for field in ('to', 'cc') for val in as1.get_objects(o, field)]
      if '@private' in aliases:
        # direct statuses get delivered to everyone they mention. note that Mastodon
        # finds mentions by parsing the status text, not from our tags, so if an
        # @-mention is in content but not in tags, we'll miss it here, and Mastodon
        # will deliver this private post to that user!
        if as1.mentions(obj):
          raise NotImplementedError("Private posts can't include @-mentions")
        data['visibility'] = 'direct'
      elif '@unlisted' in aliases and '@public' not in aliases:
        data['visibility'] = 'unlisted'
      elif as1.is_public(obj) is False:
        # TODO: convert followers collections to visibility private
        raise NotImplementedError('Only public, unlisted, and private posts are supported')

      if is_reply and base_url:
        preview_description += Markup('<span class="verb">{verb}</span> to <a href="{url}">this {post}</a>: {embed}').format(
          verb=self.TYPE_LABELS['comment'], url=base_url, post=self.TYPE_LABELS['post'],
          embed=self.embed_post(base_obj))
        data['in_reply_to_id'] = base_id
      else:
        preview_description += Markup('<span class="verb">{}</span>:').format(self.TYPE_LABELS['post'])

      num_media = len(video_audio) + len(images)
      if num_media > MAX_MEDIA:
        video_audio = video_audio[:MAX_MEDIA]
        images = images[:max(MAX_MEDIA - len(video_audio), 0)]
        logger.warning(f'Found {num_media} media! Only using the first {MAX_MEDIA}: {video_audio + images!r}')

      if preview:
        media_previews = [
          Markup('<video controls src="{url}"><a href="{url}">{name}</a></video>').format(
            url=util.get_url(va, key='stream'), name=va.get('displayName') or 'this media')
          for va in video_audio
        ] + [
          Markup('<img src="{url}" alt="{alt}" />').format(
            url=util.get_url(img), alt=img.get('displayName') or '')
          for img in images
        ]
        if media_previews:
          preview_content += Markup('<br /><br />') + Markup(' &nbsp; ').join(media_previews)
        return source.creation_result(content=preview_content,
                                      description=preview_description)

      else:
        ids = self.upload_media(video_audio + images, existing=media_ids)
        if ids:
          data['media_ids'] = ids
        resp = self._post(API_STATUSES, json=data)

    elif type == 'activity' and verb == 'follow':
      if not base_id:
        ids = as1.get_ids(obj, "object")
        user = ids[0] if ids else ''
        msg = f'Could not find user {user} to follow.'
        return source.creation_result(abort=True, error_plain=msg,
                                      error_html=util.linkify(msg, pretty=True))

      if preview:
        preview_description += Markup('<span class="verb">follow</span> this user')
        return source.creation_result(description=preview_description)
      else:
        resp = self._post(API_FOLLOW % base_id)
        resp['type'] = 'follow'

    else:
      return source.creation_result(
        abort=False,
        error_plain=f'Cannot publish type={type}, verb={verb} to Mastodon',
        error_html=Markup('Cannot publish type={type}, verb={verb} to Mastodon').format(type=type, verb=verb))

    if 'url' not in resp:
      resp['url'] = base_url

    return source.creation_result(resp)

  def base_object(self, obj):
    """Returns the "base" Mastodon object that an object operates on.

    If the object is a reply, boost, or favorite of a Mastodon post - on any
    instance - this returns that post object. The id in the returned object is
    the id of that remote post *on the local instance*. (As a Mastodon style id,
    ie an int in a string, *not* a tag URI.)

    Uses Mastodon's search API on the local instance to determine whether a URL
    is a Mastodon post, and if it is, to find or generate an id for it on the
    local instance.

    Discovered via https://mastodon.social/@jkreeftmeijer/101245063526942536

    Args:
      obj (dict): ActivityStreams object

    Returns:
      dict: minimal ActivityStreams object. Usually has at least ``id``; may
      also have ``url``, ``author``, etc.
    """
    for field in ('inReplyTo', 'object', 'target'):
      for base in as1.get_objects(obj, field):
        url = util.get_url(base) or base.get('id')
        if not url:
          return {}

        # first, check if it's on local instance
        if url.startswith(self.instance):
          return self._postprocess_base_object(base)

        # nope; try mastodon's search API
        try:
          results = self._get(API_SEARCH, params={'q': url, 'resolve': True})
        except RequestException:
          logger.info(f"{field} URL {url} doesn't look like Mastodon:")
          continue

        for field, convert_fn in (('statuses', self.status_to_object),
                                  ('accounts', self.to_as1_actor)):
          for result in results.get(field, []):
            if url in (result.get('url'), result.get('uri')):
              # found it!
              base = {**convert_fn(result), 'id': result['id']}
              return self._postprocess_base_object(base)

    return {}

  def status_url(self, id):
    """Returns the local instance URL for a status with a given id."""
    return urljoin(self.instance, f'/web/statuses/{id}')

  def upload_media(self, media, existing=None):
    """Uploads one or more images, videos, or audio files from web URLs.

    * https://docs.joinmastodon.org/methods/statuses/media/
    * https://docs.joinmastodon.org/user/posting/#attachments

    Args:
      media (sequence of dict): AS image or stream objects, eg:
        ``[{'url': 'http://picture', 'displayName': 'a thing'}, ...]``
      existing (dict): optional mapping from str URL to str media id for media
        that's already uploaded. These are returned as is, not uploaded again.

    Returns:
      list of str: media ids for uploaded and existing files
    """
    uploaded = set()  # URLs uploaded so far; for de-duping
    ids = []

    if not existing:
      existing = {}

    for obj in media:
      url = util.get_url(obj, key='stream') or util.get_url(obj)
      if not url or url in uploaded:
        continue

      uploaded.add(url)

      if id := existing.get(url):
        ids.append(id)
        continue

      # TODO: mime type check?
      with util.requests_get(url, stream=True) as fetch:
        fetch.raise_for_status()
        upload = self.upload_file(fetch.raw, util.content_type(fetch),
                                  alt=obj.get('displayName'))

      ids.append(upload['id'])

    return ids

  def upload_file(self, data, mime_type, alt=None):
    """Uploads an image, video, or audio file.

    If the server processes the file in the background, eg to transcode video,
    waits up to a minute for it to finish.

    * https://docs.joinmastodon.org/methods/media/#v2
    * https://docs.joinmastodon.org/methods/media/#get

    Args:
      data (bytes or file-like object)
      mime_type (str)
      alt (str): optional alt text

    Returns:
      dict: AS1 media object. See :meth:`Source.upload_file`.

    Raises:
      requests.Timeout: if the server doesn't finish processing the file in time
    """
    params = {}
    if alt:
      params['description'] = util.ellipsize(alt, chars=MAX_ALT_LENGTH)

    media = self._post(API_MEDIA, files={'file': ('file', data, mime_type)},
                       data=params)
    logger.info(f'Got: {media}')

    if not media.get('url'):
      id = media['id']
      for delay in MEDIA_POLL_DELAYS:
        sleep_fn(delay)
        resp = self._get(API_MEDIA_STATUS % id, return_json=False)
        media = resp.json()
        # 206 means still processing
        # https://docs.joinmastodon.org/methods/media/#206-partial-content
        #
        # Pixelfed may include a temporary url, and may return HTTP 200 with a url
        # *before* it's finished processing, due to the media_fast_process setting
        # that's on by default. so, also wait for it to generate a blurhash.
        # https://github.com/pixelfed/pixelfed/issues/8293
        #
        # TODO: Pixelfed through v0.15.2 may still optimize images after
        # generating their blurhash, which changes their bytes
        ready = resp.status_code == 200 and media.get('url')
        if ready and media.get('blurhash') != PIXELFED_PLACEHOLDER_BLURHASH:
          break
      else:
        # Pixelfed doesn't generate blurhashes for some media, eg GIFs in older
        # versions, so if that's all we're missing, use what we have
        if not ready:
          raise Timeout(f'{self.instance} is still processing {mime_type} media {id}')

      logger.info(f'{self.instance} finished processing {mime_type} media {id}: {media}')

    meta = (media.get('meta') or {}).get('original') or {}
    return util.trim_nulls({
      'id': media['id'],
      'url': media.get('url'),
      'width': meta.get('width'),
      'height': meta.get('height'),
      'duration': meta.get('duration'),
    })

  def delete(self, id):
    """Deletes a toot. The authenticated user must have authored it.

    Args:
      id (int or str): toot id (on local instance) to delete

    Returns:
      CreationResult: content is dict with ``url`` and ``id`` fields
    """
    self._delete(API_STATUS % id)
    return source.creation_result({'url': self.status_url(id)})

  def preview_delete(self, id):
    """Previews deleting a toot.

    Args:
      id (int or str): toot id (on local instance) to delete

    Returns:
      CreationResult:
    """
    # can't embed right now because embeds require standalone URL, eg
    # http://foo.com/@user/123, and we don't have the username here.
    return source.creation_result(
      description=Markup('<span class="verb">delete</span> <a href="{}">this toot</a>.').format(
        self.status_url(id)))

  def get_followers(self, user_id=None):
    """Returns the current user's followers.

    Limited to the first 10k followers.

    Args:
      user_id (str): the user to fetch followers for. If unset, defaults to
        ``self.user_id``.

    Returns:
      sequence of dict: either ActivityStreams actors
        or dicts with just the ``id`` field
    """
    return self._get_follows_or_followers(API_FOLLOWERS, user_id=user_id)

  def get_follows(self, user_id=None):
    """Returns the current user's follows.

    This will often be limited, eg to the first 10k follows,
    depending on the silo.

    Args:
      user_id (str): the user to fetch follows for. If unset, defaults to
        ``self.user_id``.

    Returns:
      sequence of dict: either ActivityStreams actors
        or dicts with just the ``id`` field
    """
    return self._get_follows_or_followers(API_FOLLOWING, user_id=user_id)

  def _get_follows_or_followers(self, api_url, user_id=None):
    follows = []
    url = api_url % (user_id or self.user_id)
    while True:
      resp = self._get(url, return_json=False)
      follows.extend(self.to_as1_actor(user) for user in resp.json())
      url = resp.links.get('next', {}).get('url')
      if len(follows) > MAX_FOLLOWING:
        follows = follows[:MAX_FOLLOWING]
      if not url or len(follows) >= MAX_FOLLOWING:
        break

    return follows

  def get_blocklist_ids(self):
    """Returns the current user's block list as a list of int account ids.

    May make multiple API calls to fully fetch large block lists.
    https://docs.joinmastodon.org/methods/accounts/blocks/

    Returns:
      sequence of int: Mastodon account ids on the current instance
    """
    ids = []
    url = API_BLOCKS
    while True:
      resp = self._get(url, return_json=False)
      ids.extend(util.trim_nulls([rel.get('id') for rel in resp.json()]))
      url = resp.links.get('next', {}).get('url')
      if not url:
        break

    return ids
