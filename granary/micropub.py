"""Micropub source class.

Micropub spec: https://micropub.spec.indieweb.org/
"""
from datetime import timedelta
import logging
import mimetypes
import threading

from cachetools import cached, TTLCache
from oauth_dropins import indieauth
import requests
from webutil import util

from . import as1
from . import microformats2
from . import source
from .source import creation_result, INCLUDE_LINK, OMIT_LINK, Source

# properties that only the Micropub server should set, never the client
SERVER_OWNED_PROPERTIES = ('url', 'uid', 'author')

# media properties that update deletes if the new object doesn't have them
MEDIA_PROPERTIES = ('photo', 'video', 'audio')

# keep this short! if a server drops support for private posts, we'd publish them
# publicly until its cached config expires
CONFIG_CACHE_TIME = timedelta(minutes=10)
CONFIG_CACHE_SIZE = 1000

# HTTP status codes that mean a server doesn't support the config query
CONFIG_UNSUPPORTED_CODES = (400, 404, 405, 501)

logger = logging.getLogger(__name__)


class Micropub(Source):
  """Micropub source class. See file docstring and :class:`Source` for details."""
  NAME = 'Micropub'
  DOMAIN = None
  BASE_URL = None

  def __init__(self, endpoint, access_token, media_endpoint=None,
               **requests_kwargs):
    """Constructor.

    Args:
      endpoint (str): Micropub endpoint URL
      access_token (str): OAuth Bearer token
      media_endpoint (str): optional media endpoint URL. If not provided,
        :meth:`upload_file` discovers it.
      requests_kwargs (dict): passed to :func:`requests.get` and
        :func:`requests.post`
    """
    assert endpoint
    assert access_token
    self.endpoint = endpoint
    self.access_token = access_token
    self.media_endpoint = media_endpoint
    self.requests_kwargs = requests_kwargs

  @classmethod
  def from_auth(cls, auth_entity, **kwargs):
    """Creates a :class:`Micropub` from an IndieAuth auth entity.

    Discovers the Micropub endpoint by fetching the entity's ``me`` URL.

    Args:
      auth_entity (oauth_dropins.indieauth.IndieAuth)
      kwargs: passed through to the constructor

    Returns:
      Micropub:
    """
    me = auth_entity.key_id()
    resp = util.requests_get(me)
    endpoint = indieauth.discover_endpoint('micropub', resp)
    assert endpoint, f"Couldn't discover Micropub endpoint for {me}"
    return cls(endpoint, auth_entity.access_token(), **kwargs)

  def _post(self, data):
    return self._request(util.requests_post, self.endpoint, json=data)

  def _request(self, fn, url, **kwargs):
    headers = {'Authorization': f'Bearer {self.access_token}'}
    resp = fn(url, headers=headers, **kwargs, **self.requests_kwargs)

    try:
      resp.raise_for_status()
    except BaseException as e:
      util.interpret_http_exception(e)
      raise

    return resp

  @cached(TTLCache(CONFIG_CACHE_SIZE, CONFIG_CACHE_TIME.total_seconds()),
          key=lambda self: (self.endpoint, self.access_token),
          lock=threading.Lock())
  def config(self):
    """Fetches this endpoint's configuration. Cached for :const:`CONFIG_CACHE_TIME`.

    https://micropub.spec.indieweb.org/#configuration

    Servers aren't required to support this, so if one returns an unexpected
    response, eg HTTP 400 or something other than a JSON object, we treat it as
    empty, as the spec recommends. Other errors, eg 401 or 503, are raised.

    Returns:
      dict: ``q=config`` response. Don't modify it, it's shared!
    """
    logger.info(f'Fetching config from {self.endpoint}')
    try:
      config = self._request(util.requests_get, self.endpoint,
                             params={'q': 'config'}).json()
    except requests.HTTPError as e:
      if e.response.status_code not in CONFIG_UNSUPPORTED_CODES:
        raise
      config = None
    except requests.JSONDecodeError:
      config = None

    logger.info(f'  got {config}')
    return config if isinstance(config, dict) else {}

  def create(self, obj, include_link=OMIT_LINK, ignore_formatting=False,
             **kwargs):
    """Creates a new Micropub post.

    https://micropub.spec.indieweb.org/#create

    If ``obj``'s audience is ``@private``, creates it with ``visibility=private``,
    but only if the server's config says it supports that. Servers ignore
    properties they don't recognize, so otherwise the post would be public.
    https://github.com/indieweb/micropub-extensions/issues/8#issuecomment-536301952

    Args:
      obj (dict): ActivityStreams object
      include_link (str)
      ignore_formatting (bool)
      kwargs: ignored, eg ``validate``

    Returns:
      CreationResult: content will be a dict with ``id`` and ``url`` keys,
      both the new post's URL, if the server returned one in its ``Location``
      response header, otherwise an empty dict.

    Raises:
      NotImplementedError: for blocks, private posts if the server doesn't support
        them, and other non-public audiences, eg followers only and DMs, since they
        would be published as public posts
    """
    mf2 = self._to_mf2(obj, ignore_formatting=ignore_formatting)
    props = mf2['properties']

    if as1.is_public(obj) is False:
      if '@private' not in [to.get('alias') for to in as1.get_objects(obj, 'to')]:
        raise NotImplementedError('Micropub only supports public and private posts')
      elif 'private' not in (self.config().get('visibility') or []):
        raise NotImplementedError(f"{self.endpoint} doesn't support private posts")
      props['visibility'] = ['private']

    url = obj.get('url')
    if include_link == INCLUDE_LINK and url:
      props['content'] = [props.get('content', [''])[0] + '\n' + url]

    resp = self._post({'type': mf2['type'], 'properties': props})
    location = resp.headers.get('Location')
    return creation_result({'id': location, 'url': location} if location else {})

  def update(self, obj, ignore_formatting=False, **kwargs):
    """Updates an existing Micropub post.

    https://micropub.spec.indieweb.org/#update

    Replaces all of the post's properties that ``obj`` has, and deletes its
    media properties that ``obj`` doesn't have, eg ``photo``, so that removing
    media from a post works.

    Args:
      obj (dict): ActivityStreams object. ``id`` or ``url`` must be the URL of
        the post to update.
      ignore_formatting (bool)
      kwargs: ignored, eg ``validate``

    Returns:
      CreationResult: content will be a dict with ``id`` and ``url`` keys,
      both the post's URL. If the server changed it and returned the new URL in
      its ``Location`` response header, they'll be the new URL.

    Raises:
      NotImplementedError: for blocks, since they would be published as public
        posts
    """
    if not (url := obj.get('id') or obj.get('url')):
      return creation_result(abort=True,
                             error_plain='Need the URL of the post to update')

    props = self._to_mf2(obj, ignore_formatting=ignore_formatting)['properties']
    logger.info(f'Updating {url} , replacing {list(props.keys())}')
    resp = self._post({
      'action': 'update',
      'url': url,
      'replace': props,
      'delete': [prop for prop in MEDIA_PROPERTIES if prop not in props],
    })

    url = resp.headers.get('Location') or url
    return creation_result({'id': url, 'url': url})

  def _to_mf2(self, obj, ignore_formatting=False):
    """Converts an AS1 object to mf2 JSON for :meth:`create` and :meth:`update`.

    Omits server-owned properties and populates ``content`` like
    :meth:`Source._content_for_create`.

    Args:
      obj (dict): ActivityStreams object
      ignore_formatting (bool)

    Returns:
      dict: mf2 JSON item

    Raises:
      NotImplementedError: for blocks, since they would be published as public
        posts
    """
    if obj.get('verb') == 'block':
      raise NotImplementedError('Micropub does not support blocks')

    mf2 = microformats2.from_as1(obj)
    props = mf2['properties']
    for prop in SERVER_OWNED_PROPERTIES:
      if val := props.pop(prop, None):
        logger.info(f'Ignoring {prop} {val}')

    if content := self._content_for_create(obj, ignore_formatting=ignore_formatting):
      props['content'] = [content]
    else:
      props.pop('content', None)

    # microformats2.from_as1 puts quoted posts in children, which Micropub doesn't
    # support. https://indieweb.org/quotation
    if quoted := as1.quoted_posts(obj):
      props['quotation-of'] = quoted

    return mf2

  def upload_file(self, data, mime_type, alt=None):
    """Uploads a file to the media endpoint.

    https://micropub.spec.indieweb.org/#media-endpoint

    Discovers the media endpoint with :meth:`config` if necessary.

    Args:
      data (bytes or file-like object)
      mime_type (str)
      alt (str): ignored, since Micropub alt text goes in the post

    Returns:
      dict: AS1 media object with ``id`` and ``url``, both the file's URL

    Raises:
      NotImplementedError: if the server doesn't have a media endpoint
      ValueError: if the media endpoint doesn't return the file's URL
    """
    if not self.media_endpoint:
      if not (media_endpoint := self.config().get('media-endpoint')):
        raise NotImplementedError(f'{self.endpoint} has no media endpoint')
      self.media_endpoint = media_endpoint

    filename = 'file' + (mimetypes.guess_extension(mime_type) or '')
    resp = self._request(util.requests_post, self.media_endpoint,
                         files={'file': (filename, data, mime_type)})
    if not (url := resp.headers.get('Location')):
      raise ValueError(f"{self.media_endpoint} didn't return the uploaded file's URL")

    return {'id': url, 'url': url}

  def delete(self, id):
    """Deletes a Micropub post.

    https://micropub.spec.indieweb.org/#delete

    Args:
      id (str): URL of the post to delete. Micropub has no other post
        identifier, so unlike other :class:`Source` subclasses, this must be
        the post's URL, not a silo-specific id.

    Returns:
      CreationResult: content will be ``{'url': id}``
    """
    self._post({'action': 'delete', 'url': id})
    return creation_result({'url': id})
