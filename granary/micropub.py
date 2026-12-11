"""Micropub source class.

Micropub spec: https://micropub.spec.indieweb.org/
"""
import logging

from oauth_dropins import indieauth
from webutil import util

from . import microformats2
from . import source
from .source import creation_result, INCLUDE_LINK, OMIT_LINK, Source

# properties that only the Micropub server should set, never the client
SERVER_OWNED_PROPERTIES = ('url', 'uid', 'author')

# media properties that update deletes if the new object doesn't have them
MEDIA_PROPERTIES = ('photo', 'video', 'audio')

logger = logging.getLogger(__name__)


class Micropub(Source):
  """Micropub source class. See file docstring and :class:`Source` for details."""
  NAME = 'Micropub'
  DOMAIN = None
  BASE_URL = None

  def __init__(self, endpoint, access_token, **requests_kwargs):
    """Constructor.

    Args:
      endpoint (str): Micropub endpoint URL
      access_token (str): OAuth Bearer token
      requests_kwargs (dict): passed to :func:`requests.post`
    """
    assert endpoint
    assert access_token
    self.endpoint = endpoint
    self.access_token = access_token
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
    headers = {'Authorization': f'Bearer {self.access_token}'}
    resp = util.requests_post(self.endpoint, json=data, headers=headers,
                              **self.requests_kwargs)

    try:
      resp.raise_for_status()
    except BaseException as e:
      util.interpret_http_exception(e)
      raise

    return resp

  def create(self, obj, include_link=OMIT_LINK, ignore_formatting=False,
             **kwargs):
    """Creates a new Micropub post.

    https://micropub.spec.indieweb.org/#create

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
      NotImplementedError: for blocks, since they would be published as public
        posts
    """
    mf2 = self._to_mf2(obj, ignore_formatting=ignore_formatting)
    props = mf2['properties']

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

    return mf2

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
