"""Unit tests for bluesky.py.

Most tests are via files in testdata/.
"""
import copy
import html
import os
from io import BytesIO
from unittest import skip
from unittest.mock import ANY, MagicMock, patch
from urllib.parse import urljoin

import arroba.did
import arroba.util
from dns.exception import DNSException
from lexrpc import Client
from lexrpc.base import AT_URI_RE, ValidationError
from multiformats import CID
from oauth_dropins.bluesky import BlueskyAuth, StoredTokenAuth
import requests
from requests.auth import HTTPBasicAuth
from requests_oauth2client import (
  DPoPKey,
  DPoPToken,
  OAuth2Client,
  TokenSerializer,
)
from webutil.appengine_config import ndb_client
from webutil import testutil, util
from webutil.testutil import NOW, requests_response
from webutil.util import HTTP_TIMEOUT, json_dumps, trim_nulls

from .. import bluesky
from ..bluesky import (
  at_uri_to_web_url,
  blob_cid,
  blob_cids,
  blob_to_url,
  Bluesky,
  did_web_to_url,
  from_as1,
  from_as1_to_strong_ref,
  LEXRPC,
  BOT_LABEL,
  NO_UNAUTHENTICATED_LABEL,
  to_as1,
  to_external_embed,
  url_to_did_web,
  web_url_to_at_uri,
)
from ..source import ALL, FRIENDS, INCLUDE_LINK, ME, OMIT_LINK, SELF

ACTOR_AS = {
  'objectType': 'person',
  'id': 'did:web:alice.com',
  'displayName': 'Alice',
  'image': [{'url': 'https://alice.com/alice.jpg'}],
  'url': 'https://alice.com/',
  'summary': 'hi there',
}
ACTOR_AS_FOLLOW_COLLECTIONS = {
  **ACTOR_AS,
  'followers': {'totalItems': 456},
  'following': {'totalItems': 123},
}
ACTOR_PROFILE_VIEW_BSKY = {
  '$type': 'app.bsky.actor.defs#profileView',
  'did': 'did:web:alice.com',
  'handle': 'alice.com',
  'displayName': 'Alice',
  'avatar': 'https://alice.com/alice.jpg',
  'description': 'hi there',
  'website': 'https://alice.com/',
  'fooOriginalDescription': 'hi there',
  'fooOriginalUrl': 'https://alice.com/',
}
ACTOR_PROFILE_VIEW_DETAILED_BSKY = {
  **ACTOR_PROFILE_VIEW_BSKY,
  '$type': 'app.bsky.actor.defs#profileViewDetailed',
  'followersCount': 456,
  'followsCount': 123,
}
NEW_BLOB = {  # new blob format: https://atproto.com/specs/data-model#blob-type
  '$type': 'blob',
  'ref': {'$link': 'bafkreicqpqncshdd27sgztqgzocd3zhhqnnsv6slvzhs5uz6f57cq6lmtq'},
  'mimeType': 'image/jpeg',
  'size': 154296,
}
NEW_BLOB_URL = 'https://bsky.social/xrpc/com.atproto.sync.getBlob?did=did:plc:foo&cid=bafkreicqpqncshdd27sgztqgzocd3zhhqnnsv6slvzhs5uz6f57cq6lmtq'
VIDEO_THUMBNAIL_URL = 'https://video.bsky.app/watch/did%3Aplc%3Afoo/bafkreicqpqncshdd27sgztqgzocd3zhhqnnsv6slvzhs5uz6f57cq6lmtq/thumbnail.jpg'
OLD_BLOB = {  # old blob format: https://atproto.com/specs/data-model#blob-type
  'cid': 'bafyjrot',
  'mimeType': 'image/jpeg',
}
OLD_BLOB_URL = 'https://bsky.social/xrpc/com.atproto.sync.getBlob?did=did:plc:foo&cid=bafyjrot'
ACTOR_PROFILE_BSKY = {
  '$type': 'app.bsky.actor.profile',
  'displayName': 'Alice',
  'avatar': NEW_BLOB,
  'banner': OLD_BLOB,
  'description': 'hi there',
  'fooOriginalDescription': 'hi there',
  'fooOriginalUrl': 'https://alice.com/',
}

POST_AS = {
  'objectType': 'activity',
  'id': 'at://did:al:ice/app.bsky.feed.post/tid',
  'verb': 'post',
  'actor': ACTOR_AS,
  'object': {
    'objectType': 'note',
    'id': 'at://did:al:ice/app.bsky.feed.post/tid',
    'url': 'https://bsky.app/profile/did:al:ice/post/tid',
    'published': '2007-07-07T03:04:05.000Z',
    'content': 'My original post',
  }
}
POST_BSKY = {
  '$type': 'app.bsky.feed.post',
  'text': 'My original post',
  'fooOriginalText': 'My original post',
  'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
  'createdAt': '2007-07-07T03:04:05.000Z',
}
POST_VIEW_BSKY = {
  '$type': 'app.bsky.feed.defs#postView',
  'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
  'cid': '',
  'record': {
    '$type': 'app.bsky.feed.post',
    'text': 'My original post',
    'fooOriginalText': 'My original post',
    'fooOriginalUrl': 'https://bsky.app/profile/alice.com/post/tid',
    'createdAt': '2007-07-07T03:04:05.000Z',
  },
  'author': {
    '$type': 'app.bsky.actor.defs#profileViewBasic',
    'did': '',
    'handle': '',
  },
  'replyCount': 0,
  'repostCount': 0,
  'likeCount': 0,
  'indexedAt': '2022-01-02T03:04:05.000Z',
}

POST_AUTHOR_AS = copy.deepcopy(POST_AS)
POST_AUTHOR_AS['object'].update({
  'author': ACTOR_AS,
  'url': 'https://bsky.app/profile/alice.com/post/tid',
})
POST_AUTHOR_PROFILE_AS = copy.deepcopy(POST_AUTHOR_AS)
POST_AUTHOR_PROFILE_AS['object']['author'].update({
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
})
POST_AUTHOR_PROFILE_AS['actor'].update({
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
})
POST_AUTHOR_PROFILE_TAG_ID_AS = copy.deepcopy(POST_AUTHOR_PROFILE_AS)
POST_AUTHOR_PROFILE_TAG_ID_AS['id'] = POST_AUTHOR_PROFILE_TAG_ID_AS['object']['id'] = \
  'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid'
POST_AUTHOR_BSKY = copy.deepcopy(POST_VIEW_BSKY)
POST_AUTHOR_BSKY['author'] = {
  **ACTOR_PROFILE_VIEW_BSKY,
  '$type': 'app.bsky.actor.defs#profileViewBasic',
}
POST_FEED_VIEW_BSKY = {
  '$type': 'app.bsky.feed.defs#feedViewPost',
  'post': POST_AUTHOR_BSKY,
}

FACET_LINK = {
  '$type': 'app.bsky.richtext.facet',
  'features': [{
    '$type': 'app.bsky.richtext.facet#link',
    'uri': 'http://my/link',
  }],
  'index': {
    'byteStart': 3,
    'byteEnd': 11,
  },
}
TAG_LINK = {
  'objectType': 'article',
  'url': 'http://my/link',
  'displayName': 'original',
  'startIndex': 3,
  'length': 8,
}
POST_BSKY_FACET_HASHTAG = {
  '$type': 'app.bsky.feed.post',
  'text': 'foo #hache-☕ bar',
  'fooOriginalText': 'foo #hache-☕ bar',
  'createdAt': '2007-07-07T03:04:05.000Z',
  'facets': [{
    '$type': 'app.bsky.richtext.facet',
    'features': [{
      '$type': 'app.bsky.richtext.facet#tag',
      'tag': 'hache-☕',
    }],
    'index': {
      'byteStart': 4,
      'byteEnd': 14,
    },
  }],
}
NOTE_AS_TAG_HASHTAG = {
  'objectType': 'note',
  'published': '2007-07-07T03:04:05.000Z',
  'content': 'foo #hache-☕ bar',
  'tags': [{
    'objectType': 'hashtag',
    'displayName': 'hache-☕',
    'startIndex': 4,
    'length': 8,
    'url': 'https://bsky.app/search?q=%23hache-%E2%98%95',
  }],
}
FACET_MENTION = {
  '$type': 'app.bsky.richtext.facet',
  'features': [{
    '$type': 'app.bsky.richtext.facet#mention',
    'did': 'did:plc:foo',
  }],
  'index': {
    'byteStart': 5,
    'byteEnd': 12,
  },
}
TAG_MENTION_DID = {
  'objectType': 'mention',
  'url': 'did:plc:foo',
  'displayName': 'you.com',
}
TAG_MENTION_URL = {
  'objectType': 'mention',
  'url': 'https://bsky.app/profile/did:plc:foo',
  'displayName': 'you.com',
}
NOTE_AS_TAG_MENTION_URL = {
  'objectType': 'note',
  'content': 'foo @you.com bar',
  'tags': [{
    **TAG_MENTION_URL,
    'startIndex': 4,
    'length': 8,
  }]
}
NOTE_AS_TAG_MENTION_DID = copy.deepcopy(NOTE_AS_TAG_MENTION_URL)
NOTE_AS_TAG_MENTION_DID['tags'][0].update(TAG_MENTION_DID)
POST_BSKY_FACET_MENTION = {
  '$type': 'app.bsky.feed.post',
  'text': 'foo @you.com bar',
  'fooOriginalText': 'foo @you.com bar',
  'createdAt': '2022-01-02T03:04:05.000Z',
  'facets': [{
    '$type': 'app.bsky.richtext.facet',
    'features': [{
      '$type': 'app.bsky.richtext.facet#mention',
      'did': 'did:plc:foo',
    }],
    'index': {
      'byteStart': 4,
      'byteEnd': 12,
    },
  }],
}
EMBED_EXTERNAL = {
  'description': '',
  'title': 'a link',
  'uri': 'http://my/link',
}
EMBED_EXTERNAL_ATTACHMENT = {
  'objectType': 'link',
  'url': 'http://my/link',
  'displayName': 'a link',
}
POST_AS_EMBED = {
  **POST_AS['object'],
  'attachments': [EMBED_EXTERNAL_ATTACHMENT],
}
POST_BSKY_EMBED = {
  **POST_BSKY,
  'embed': {
    '$type': 'app.bsky.embed.external',
    'external': {
      '$type': 'app.bsky.embed.external#external',
      **EMBED_EXTERNAL,
    },
  },
}
POST_AS_EMBED_IMAGE = {
  **POST_AS_EMBED,
  'attachments': [{
    **EMBED_EXTERNAL_ATTACHMENT,
    'image': [{'url': NEW_BLOB_URL}],
  }],
}

POST_VIEW_BSKY_EMBED = copy.deepcopy(POST_VIEW_BSKY)
POST_VIEW_BSKY_EMBED['record'].update({
  'embed': POST_BSKY_EMBED['embed'],
  'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
})
POST_VIEW_BSKY_EMBED['embed'] = {
  '$type': 'app.bsky.embed.external#view',
  'external': {
    '$type': 'app.bsky.embed.external#viewExternal',
    **EMBED_EXTERNAL,
  },
}
POST_AS_IMAGES = copy.deepcopy(POST_AS)
POST_AS_IMAGES['object']['image'] = [{
  'url': NEW_BLOB_URL,
  'displayName': 'my alt text',
}]

EMBED_IMAGES = {
  '$type': 'app.bsky.embed.images',
  'images': [{
    '$type': 'app.bsky.embed.images#image',
    'alt': 'my alt text',
    'image': NEW_BLOB,
  }],
}
POST_BSKY_IMAGES = copy.deepcopy(POST_BSKY)
POST_BSKY_IMAGES['embed'] = EMBED_IMAGES

POST_VIEW_BSKY_IMAGES = copy.deepcopy(POST_VIEW_BSKY)
POST_VIEW_BSKY_IMAGES['record']['embed'] = EMBED_IMAGES
POST_VIEW_BSKY_IMAGES['embed'] = {
  '$type': 'app.bsky.embed.images#view',
  'images': [{
    '$type': 'app.bsky.embed.images#viewImage',
    'alt': 'my alt text',
    'fullsize': NEW_BLOB_URL,
    'thumb': NEW_BLOB_URL,
  }],
}

GALLERY_URLS = [f'http://pic/{i}' for i in range(1, 6)]
POST_AS_GALLERY = copy.deepcopy(POST_AS)
POST_AS_GALLERY['object'].update({
  'image': [{
    'url': url,
    # DEFAULT_ASPECT_RATIO
    'width': 1,
    'height': 1,
  } for url in GALLERY_URLS],
})

EMBED_GALLERY_RECORD = {
  '$type': 'app.bsky.embed.gallery',
  'items': [{
    '$type': 'app.bsky.embed.gallery#image',
    'alt': '',
    'image': NEW_BLOB,
    'aspectRatio': bluesky.DEFAULT_ASPECT_RATIO,
  } for _ in GALLERY_URLS],
}
EMBED_GALLERY_VIEW = {
  '$type': 'app.bsky.embed.gallery#view',
  'items': [{
    '$type': 'app.bsky.embed.gallery#viewImage',
    'fullsize': url,
    'thumbnail': url,
    'aspectRatio': bluesky.DEFAULT_ASPECT_RATIO,
  } for url in GALLERY_URLS],
}
POST_BSKY_GALLERY = {
  **POST_BSKY,
  'embed': EMBED_GALLERY_RECORD,
}

POST_AS_VIDEO = copy.deepcopy(POST_AS)
POST_AS_VIDEO['object']['attachments'] = [{
  'objectType': 'video',
  'image': VIDEO_THUMBNAIL_URL,
  'displayName': 'my alt text',
  'stream': {
    'url': NEW_BLOB_URL,
    'mimeType': 'video/mp4',
    # 'duration': 123,
    # 'size': 4567,
  }
}]

EMBED_VIDEO = {
  '$type': 'app.bsky.embed.video',
  'video': {
    **NEW_BLOB,
    'mimeType': 'video/mp4',
  },
  'alt': 'my alt text',
}
POST_BSKY_VIDEO = copy.deepcopy(POST_BSKY)
POST_BSKY_VIDEO['embed'] = EMBED_VIDEO

POST_SPARK = {
  '$type': 'so.sprk.feed.post',
  'caption': {'text': 'My original post'},
  'fooOriginalText': 'My original post',
  'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
  'createdAt': '2007-07-07T03:04:05.000Z',
}
POST_SPARK_IMAGES = {
  **POST_SPARK,
  'media': {
    '$type': 'so.sprk.media.images',
    'images': [{
      'alt': 'my alt text',
      'image': NEW_BLOB,
    }],
  },
}
POST_SPARK_VIDEO = {
  **POST_SPARK,
  'media': {
    **EMBED_VIDEO,
    '$type': 'so.sprk.media.video',
  },
}

GRAIN_GALLERY = {
  '$type': 'social.grain.gallery',
  'title': '',
  'description': 'My original post',
  'fooOriginalText': 'My original post',
  'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
  'createdAt': '2007-07-07T03:04:05.000Z',
}
GRAIN_PHOTO = {
  '$type': 'social.grain.photo',
  'photo': NEW_BLOB,
  'alt': 'my alt text',
  'aspectRatio': bluesky.DEFAULT_ASPECT_RATIO,
  'createdAt': '2007-07-07T03:04:05.000Z',
}
GRAIN_ITEM = {
  '$type': 'social.grain.gallery.item',
  'position': 0,
  'createdAt': '2007-07-07T03:04:05.000Z',
}

POST_VIEW_BSKY_VIDEO = copy.deepcopy(POST_VIEW_BSKY)
POST_VIEW_BSKY_VIDEO['record']['embed'] = EMBED_VIDEO
POST_VIEW_BSKY_VIDEO['embed'] = {
  '$type': 'app.bsky.embed.video#view',
  'cid': NEW_BLOB['ref']['$link'],
  'playlist': '?',
  'alt': 'my alt text',
}

POST_AS_AUDIO = copy.deepcopy(POST_AS)
POST_AS_AUDIO['object']['attachments'] = [{
  'objectType': 'audio',
  'displayName': 'my alt text',
  'stream': {
    'url': 'https://instance.name/audio.mp3',
    'mimeType': 'audio/mpeg',
  }
}]

POST_BSKY_AUDIO = {
  **POST_BSKY,
  'embed': {
    '$type': 'app.bsky.embed.external',
    'external': {
      '$type': 'app.bsky.embed.external#external',
      'description': '',
      'title': '[Audio] Original post on bsky.app',
      'uri': 'https://bsky.app/profile/did:al:ice/post/tid',
    },
  },
}

REPLY_AS = {
  'objectType': 'activity',
  'verb': 'post',
  'object': {
    'objectType': 'comment',
    'published': '2008-08-08T03:04:05.000Z',
    'content': 'I hereby reply to this',
    'id': 'at://did:dy:d/app.bsky.feed.post/tid',
    'url': 'https://bsky.app/profile/did:dy:d/post/tid',
    'inReplyTo': [{
      'id': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
      'url': 'https://bsky.app/profile/did:al:ice/post/parent-tid',
    }],
  },
}
REPLY_BSKY = {
  '$type': 'app.bsky.feed.post',
  'text': 'I hereby reply to this',
  'fooOriginalText': 'I hereby reply to this',
  'fooOriginalUrl': 'https://bsky.app/profile/did:dy:d/post/tid',
  'createdAt': '2008-08-08T03:04:05.000Z',
  'reply': {
    '$type': 'app.bsky.feed.post#replyRef',
    'root': {
      'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
      'cid': 'my+root+syd',
    },
    'parent': {
      'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
      'cid': 'my+parent+syd',
    },
  },
}
REPLY_BSKY_NO_CIDS = copy.deepcopy(REPLY_BSKY)
REPLY_BSKY_NO_CIDS['reply']['parent']['cid'] = \
  REPLY_BSKY_NO_CIDS['reply']['root']['cid'] = ''
REPLY_POST_VIEW_BSKY = copy.deepcopy(POST_VIEW_BSKY)
REPLY_POST_VIEW_BSKY.update({
  'uri': 'at://did:dy:d/app.bsky.feed.post/tid',
  'record': REPLY_BSKY,
})

# Replies to non-Bluesky posts, but which are syndicated to Bluesky.
# The object will have several inReplyTo URLs - Granary should pick the
# correct one.
REPLY_TO_WEBSITE_AS = copy.deepcopy(REPLY_AS)
REPLY_TO_WEBSITE_AS['object']['inReplyTo'] = [
  {'url': 'http://example.com/post'},
  {'url': 'https://mastodon.social/@alice/post'},
  {'url': 'https://bsky.app/profile/did:al:ice/post/parent-tid'},
]

REPOST_AS = {
  'objectType': 'activity',
  'verb': 'share',
  'actor': {
    'objectType': 'person',
    'id': 'did:web:bob.com',
    'displayName': 'Bob',
    'url': 'https://bsky.app/profile/bob.com',
    'urls': ['https://bsky.app/profile/bob.com', 'https://bob.com/'],
  },
  'object': POST_AUTHOR_PROFILE_AS['object'],
}
REPOST_PROFILE_AS = copy.deepcopy(REPOST_AS)
REPOST_PROFILE_AS['object']['id'] = 'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid'
REPOST_PROFILE_AS['actor'].update({
  'username': 'bob.com',
    'url': 'https://bsky.app/profile/bob.com',
    'urls': ['https://bsky.app/profile/bob.com', 'https://bob.com/'],
})

REPOST_BSKY = {
  '$type': 'app.bsky.feed.repost',
  'subject': {
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
  },
  'createdAt': '2022-01-02T03:04:05.000Z',
}
REPOST_BSKY_NO_CIDS = copy.deepcopy(REPOST_BSKY)
REPOST_BSKY_NO_CIDS['subject']['cid'] = ''
REPOST_BSKY_REASON = {
  '$type': 'app.bsky.feed.defs#reasonRepost',
  'by': {
    '$type': 'app.bsky.actor.defs#profileViewBasic',
    'did': 'did:web:bob.com',
    'handle': 'bob.com',
    'displayName': 'Bob',
    'website': 'https://bsky.app/profile/bob.com',
    'fooOriginalUrl': 'https://bsky.app/profile/bob.com',
  },
  'indexedAt': '2022-01-02T03:04:05.000Z',
}
REPOST_BSKY_FEED_VIEW_POST = {
  '$type': 'app.bsky.feed.defs#feedViewPost',
  'post': copy.deepcopy(POST_AUTHOR_BSKY),
  'reason': REPOST_BSKY_REASON,
}
REPOST_BSKY_FEED_VIEW_POST['post']['author'].update({
  'website': 'https://bsky.app/profile/alice.com',
  'fooOriginalUrl': 'https://bsky.app/profile/alice.com',
})

THREAD_REPLY_AS = copy.deepcopy(REPLY_AS['object'])
THREAD_REPLY_AS['id'] = 'tag:bsky.app:at://did:dy:d/app.bsky.feed.post/tid'
THREAD_REPLY2_AS = copy.deepcopy(REPLY_AS['object'])
THREAD_REPLY2_AS['id'] = 'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid2'
THREAD_REPLY2_AS['url'] = 'https://bsky.app/profile/did:al:ice/post/tid2'
THREAD_REPLY2_AS['inReplyTo'] = [{
  'id': 'at://did:al:ice/app.bsky.feed.post/tid',
  'url': 'https://bsky.app/profile/did:al:ice/post/tid'
}]
THREAD_AS = copy.deepcopy(POST_AS)
THREAD_AS['id'] = THREAD_AS['object']['id'] = \
  'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid'
THREAD_AS['object']['replies'] = {'items': [THREAD_REPLY_AS, THREAD_REPLY2_AS]}
THREAD_AS['object']['author'] = {
  **ACTOR_AS,
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
}
THREAD_AS['object']['url'] = 'https://bsky.app/profile/alice.com/post/tid'
THREAD_AS['actor'].update({
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
})

THREAD_BSKY = {
  '$type': 'app.bsky.feed.defs#threadViewPost',
  'post': POST_AUTHOR_BSKY,
  'replies': [{
    '$type': 'app.bsky.feed.defs#threadViewPost',
    'post': copy.deepcopy(REPLY_POST_VIEW_BSKY),
    'replies': [{
      '$type': 'app.bsky.feed.defs#threadViewPost',
      'post': copy.deepcopy(REPLY_POST_VIEW_BSKY),
      'replies': [],
    }],
  }],
}
THREAD_BSKY['replies'][0]['replies'][0]['post'].update({
  'uri': 'at://did:al:ice/app.bsky.feed.post/tid2'
})
THREAD_BSKY['replies'][0]['replies'][0]['post']['record']['reply'].update({
  'parent': {
    '$type': 'com.atproto.repo.strongRef',
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
  }
})

BLOB = {
  '$type': 'blob',
  'ref': 'sydddddd',
  'mimeType': 'image/png',
  'size': 13,
}

POST_FEED_VIEW_WITH_LIKES_BSKY = copy.deepcopy(POST_FEED_VIEW_BSKY)
POST_FEED_VIEW_WITH_LIKES_BSKY['post']['likeCount'] = 1
POST_FEED_VIEW_WITH_REPOSTS_BSKY = copy.deepcopy(POST_FEED_VIEW_BSKY)
POST_FEED_VIEW_WITH_REPOSTS_BSKY['post']['repostCount'] = 1
POST_FEED_VIEW_WITH_REPLIES_BSKY = copy.deepcopy(POST_FEED_VIEW_BSKY)
POST_FEED_VIEW_WITH_REPLIES_BSKY['post']['replyCount'] = 1

LIKE_AS = {
  'objectType': 'activity',
  'verb': 'like',
  'id': 'at://alice.com/app.bsky.feed.like/123',
  'url': 'https://bsky.app/profile/did:al:ice/post/tid#liked_by_alice.com',
  'object': 'at://did:al:ice/app.bsky.feed.post/tid',
  'published': '2022-01-02T03:04:05.000Z',
}
LIKE_BSKY = {
  '$type': 'app.bsky.feed.like',
  'subject': {
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
  },
  'createdAt': '2022-01-02T03:04:05.000Z',
}
GET_LIKES_LIKE_BSKY = {
  '$type': 'app.bsky.feed.getLikes#like',
  'indexedAt': '2022-01-02T03:04:05.000Z',
  'createdAt': '2008-08-08T03:04:05.000Z',
  'actor': ACTOR_PROFILE_VIEW_BSKY,
}

POST_AUTHOR_PROFILE_WITH_LIKES_AS = copy.deepcopy(POST_AUTHOR_PROFILE_TAG_ID_AS)
POST_AUTHOR_PROFILE_WITH_LIKES_AS['object']['tags'] = [{
  'author': copy.deepcopy(ACTOR_AS),
  'id': 'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid_liked_by_did:web:alice.com',
  'objectType': 'activity',
  'verb': 'like',
  'url': 'https://bsky.app/profile/alice.com/post/tid#liked_by_did:web:alice.com',
  'object': {'url': 'https://bsky.app/profile/alice.com/post/tid'}
}]
POST_AUTHOR_PROFILE_WITH_LIKES_AS['object']['tags'][0]['author'].update({
  'id': 'tag:bsky.app:did:web:alice.com',
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
})

POST_AUTHOR_PROFILE_WITH_REPOSTS_AS = copy.deepcopy(POST_AUTHOR_PROFILE_TAG_ID_AS)
POST_AUTHOR_PROFILE_WITH_REPOSTS_AS['object']['tags'] = [{
  'author': copy.deepcopy(ACTOR_AS),
  'id': 'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid_reposted_by_did:web:alice.com',
  'objectType': 'activity',
  'verb': 'share',
  'url': 'https://bsky.app/profile/alice.com/post/tid#reposted_by_did:web:alice.com',
  'object': {'url': 'https://bsky.app/profile/alice.com/post/tid'}
}]
POST_AUTHOR_PROFILE_WITH_REPOSTS_AS['object']['tags'][0]['author'].update({
  'id': 'tag:bsky.app:did:web:alice.com',
  'username': 'alice.com',
  'url': 'https://bsky.app/profile/alice.com',
  'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
})

FOLLOW_AS = {
  'objectType': 'activity',
  'verb': 'follow',
  'actor': 'did:al:ice',
  'object': 'did:bo:b',
}
FOLLOW_BSKY = {
  '$type': 'app.bsky.graph.follow',
  'subject': 'did:bo:b',
  'createdAt': '2022-01-02T03:04:05.000Z'
}

STARTER_PACK_EMBED = {
  '$type': 'app.bsky.embed.record#view',
  'record': {
    '$type': 'app.bsky.graph.defs#starterPackViewBasic',
    'uri': 'at://did:th:em/app.bsky.starTer/tid',
    'cid': 'other+syd',
    'record': {},
    'creator': POST_AUTHOR_BSKY['author'],
    'indexedAt': '2022-01-02T03:04:05.000Z',
  },
}


class BlueskyTest(testutil.TestCase):

  def setUp(self):
    super().setUp()

    # arroba env vars
    os.environ.update({
      'APPVIEW_HOST': 'appview.invalid',
      'BGS_HOST': 'bgs.invalid',
      'PDS_HOST': 'pds.invalid',
      'PLC_HOST': 'plc.invalid',
    })

    arroba.did.resolve_handle.cache.clear()
    arroba.did.resolve_plc.cache.clear()
    arroba.did.resolve_web.cache.clear()

    self.bs = Bluesky(handle='handull', did='did:dy:d', pds_url=bluesky.DEFAULT_PDS,
                      access_token='towkin')
    util.now = lambda **kwargs: testutil.NOW

  def assert_equals(self, expected, actual, **kwargs):
    return super().assert_equals(expected, actual, in_order=True, **kwargs)

  def assert_call(self, mock, method, json=None, service=bluesky.DEFAULT_PDS,
                  headers=None, auth=None):
    if headers is None:
      headers = {
        'Content-Type': 'application/json',
        'User-Agent': util.user_agent,
      }
      if service == bluesky.DEFAULT_PDS:
        headers['Authorization'] = 'Bearer towkin'

    auth_kwarg = {}
    if service == bluesky.DEFAULT_PDS:
      auth_kwarg = {'auth': auth}

    mock.assert_any_call(urljoin(service, f'/xrpc/{method}'), data=None,
                         json=json, headers=headers, **auth_kwarg)

  @staticmethod
  def from_as1(obj, **kwargs):
    return from_as1(obj, original_fields_prefix='foo', **kwargs)

  def test_url_to_did_web(self):
    for bad in None, '', 'foo', 'did:web:bar.com':
      with self.assertRaises(ValueError):
        url_to_did_web(bad)

    self.assertEqual('did:web:foo.com', url_to_did_web('https://foo.com'))
    self.assertEqual('did:web:foo.com', url_to_did_web('https://foo.com/'))
    self.assertEqual('did:web:foo.com', url_to_did_web('https://foo.com:3000'))
    self.assertEqual('did:web:foo.bar.com', url_to_did_web('https://foo.bar.com/baz/baj'))

  def test_url_to_did_web_trailing_dot(self):
    self.assertEqual('did:web:foo.com', url_to_did_web('https://foo.com./bar'))

  def test_url_to_did_web_uppercase_host(self):
    self.assertEqual('did:web:foo.com', url_to_did_web('https://FOO.com'))

  def test_did_web_to_url(self):
    for bad in None, '', 'foo' 'https://bar.com', 'did:web:foo.com:path':
      with self.assertRaises(ValueError):
        did_web_to_url(bad)

    self.assertEqual('https://foo.com/', did_web_to_url('did:web:foo.com'))
    self.assertEqual('https://foo.bar.com/', did_web_to_url('did:web:foo.bar.com'))

  def test_user_url(self):
    self.assertEqual('https://bsky.app/profile/snarfed.org',
                     Bluesky.user_url('snarfed.org'))

    self.assertEqual('https://bsky.app/profile/snarfed.org',
                     Bluesky.user_url('@snarfed.org'))

  def test_to_as1_actor(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Alice',
      'summary': 'hi there',
    }, Bluesky.to_as1_actor(ACTOR_PROFILE_BSKY))

  def test_to_as1_actor_with_pinned_post(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Alice',
      'summary': 'hi there',
      'featured': {
        'totalItems': 1,
        'items': ['at://did:web:alice.com/app.bsky.feed.post/pinned-post-id'],
      },
    }, Bluesky.to_as1_actor({
      **ACTOR_PROFILE_BSKY,
      'pinnedPost': {
        'uri': 'at://did:web:alice.com/app.bsky.feed.post/pinned-post-id',
        'cid': 'bafyrei...',
      },
    }))

  def test_to_as1_actor_with_pinned_post_str_instead_of_dict(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Alice',
      'summary': 'hi there',
    }, Bluesky.to_as1_actor({
      **ACTOR_PROFILE_BSKY,
      'pinnedPost': 'at://did:web:alice.com/app.bsky.feed.post/pinned-post-id',
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:plc:foo/community.lexicon.payments.webMonetization/self',
    'value': {
      '$type': 'community.lexicon.payments.webMonetization',
      'address': 'http://wal/let',
    },
  }))
  def test_to_as1_actor_with_webMonetization(self, mock_get):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'displayName': 'Alice',
      'monetization': 'http://wal/let',
    }, Bluesky.to_as1_actor({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
    }, client=self.bs.client, repo_did='did:plc:foo'))

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Aplc%3Afoo&collection=community.lexicon.payments.webMonetization&rkey=self')

  def test_post_url(self):
    self.assertEqual('https://bsky.app/profile/snarfed.org/post/3jv3wdw2hkt25',
                     Bluesky.post_url('snarfed.org', '3jv3wdw2hkt25'))

  def test_at_uri_to_web_url(self):
    self.assertEqual(None, at_uri_to_web_url(''))

    at_uri = 'at://did:plc:asdf/app.bsky.feed.post/3jv3wdw2hkt25'
    self.assertEqual(
      'https://bsky.app/profile/did:plc:asdf/post/3jv3wdw2hkt25',
      at_uri_to_web_url(at_uri))
    self.assertEqual(
      'https://bsky.app/profile/snarfed.org/post/3jv3wdw2hkt25',
      at_uri_to_web_url(at_uri, handle='snarfed.org'))

    at_uri_profile = 'at://did:plc:asdf'
    self.assertEqual(
      'https://bsky.app/profile/did:plc:asdf',
      at_uri_to_web_url(at_uri_profile))
    self.assertEqual(
      'https://bsky.app/profile/snarfed.org',
      at_uri_to_web_url(at_uri_profile, handle='snarfed.org'))

    self.assertEqual(
      'https://bsky.app/profile/did:plc:asdf/lists/123',
      at_uri_to_web_url('at://did:plc:asdf/app.bsky.graph.list/123'))

    self.assertEqual(
      'https://sprk.so/post/did:plc:asdf/123',
      at_uri_to_web_url('at://did:plc:asdf/so.sprk.feed.post/123'))

    self.assertEqual(
      'https://bsky.app/profile/did:plc:asdf',
      at_uri_to_web_url('at://did:plc:asdf/app.bsky.actor.profile/self'))
    self.assertEqual(
      'https://sprk.so/profile/did:plc:asdf',
      at_uri_to_web_url('at://did:plc:asdf/so.sprk.actor.profile/self'))
    self.assertEqual(
      'https://sprk.so/profile/snarfed.org',
      at_uri_to_web_url('at://did:plc:asdf/so.sprk.actor.profile/self',
                        handle='snarfed.org'))
    self.assertEqual(
      'https://grain.social/profile/snarfed.org',
      at_uri_to_web_url('at://did:plc:asdf/social.grain.actor.profile/self',
                        handle='snarfed.org'))
    self.assertEqual(
      'https://grain.social/profile/snarfed.org/gallery/123',
      at_uri_to_web_url('at://did:plc:asdf/social.grain.gallery/123',
                        handle='snarfed.org'))

    with self.assertRaises(ValueError):
      at_uri_to_web_url('http://not/at/uri')

  def test_web_url_to_at_uri(self):
    for url, expected in (
        ('', None),
        ('https://bsky.app/profile/foo.com',
         'at://foo.com/app.bsky.actor.profile/self'),
        ('https://bsky.app/profile/did:plc:foo',
         'at://did:plc:foo/app.bsky.actor.profile/self'),
        ('https://bsky.app/profile/did:plc:foo/post/3jv3wdw2hkt25',
         'at://did:plc:foo/app.bsky.feed.post/3jv3wdw2hkt25'),
        ('https://bsky.app/profile/bsky.app/feed/mutuals',
         'at://bsky.app/app.bsky.feed.generator/mutuals'),
        ('https://bsky.app/profile/bsky.app/feed/mutuals',
         'at://bsky.app/app.bsky.feed.generator/mutuals'),
        ('https://bsky.app/profile/did:plc:123/lists/abc',
         'at://did:plc:123/app.bsky.graph.list/abc'),
        ('https://bsky.app/profile/foo.com/lists/abc',
         'at://foo.com/app.bsky.graph.list/abc'),
        ('https://sprk.so/profile/foo.com',
         'at://foo.com/so.sprk.actor.profile/self'),
        ('https://sprk.so/profile/did:plc:foo',
         'at://did:plc:foo/so.sprk.actor.profile/self'),
        ('https://sprk.so/post/did:plc:foo/3jv3wdw2hkt25',
         'at://did:plc:foo/so.sprk.feed.post/3jv3wdw2hkt25'),
    ):
      with self.subTest(url=url):
        self.assertEqual(expected, web_url_to_at_uri(url))

      self.assertEqual(
        'at://did:plc:foo/app.bsky.actor.profile/self',
        web_url_to_at_uri('https://bsky.app/profile/foo.com', handle='foo.com',
                          did='did:plc:foo'))

      self.assertEqual(
        'at://foo.com/app.bsky.actor.profile/self',
        web_url_to_at_uri('https://bsky.app/profile/foo.com', did='did:plc:foo')
      )

      self.assertEqual(
        'at://foo.com/app.bsky.actor.profile/self',
        web_url_to_at_uri('https://bsky.app/profile/foo.com', handle='foo.com')
      )

      self.assertEqual(
        'at://foo.com/app.bsky.actor.profile/self',
        web_url_to_at_uri('https://bsky.app/profile/foo.com',
                          handle='alice.com', did='did:plc:foo'))

    for url in ('at://foo', 'http://not/bsky.app', 'https://bsky.app/x',
                'https://bsky.app/profile/foo.bsky.social,[object%20Object]'):
      with self.assertRaises(ValueError):
        web_url_to_at_uri(url)

  def test_from_as1_to_strong_ref(self):
    for obj, at_uri in (
        ('', ''),
        ('at://f.oo/b.ar.xY/baz', 'at://f.oo/b.ar.xY/baz'),
        ('at://did:fo:o/app.bsky.actor.profile/self',
         'at://did:fo:o/app.bsky.actor.profile/self'),
        ('https://bsky.app/profile/foo/post/bar', 'at://foo/app.bsky.feed.post/bar'),
        ('baz biff', ''),
        ({}, ''),
        ({'id': 'foo'}, ''),
        ({'id': 'at://f.oo/b.ar.xY/baz'}, 'at://f.oo/b.ar.xY/baz'),
        ({'url': 'https://bsky.app/profile/f.oo/post/bar'},
         'at://f.oo/app.bsky.feed.post/bar'),
        ({'url': ['at://f.oo/b.ar.xY/baz', 'xyz']}, 'at://f.oo/b.ar.xY/baz'),
    ):
      with self.subTest(obj=obj):
        self.assertEqual({'uri': at_uri, 'cid': ''}, from_as1_to_strong_ref(obj))

  @patch.object(util.session, 'get')
  def test_from_as1_to_strong_ref_client_value_false(self, mock_get):
    ref = {
      'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
      'cid': 'sydddddd',
    }
    mock_get.return_value = requests_response({**ref, 'value': {'x': 'y'}})

    self.assertEqual(ref, from_as1_to_strong_ref({
      'url': 'https://bsky.app/profile/did:fo:o/post/bar',
    }, client=self.bs.client, value=False))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Afo%3Ao&collection=app.bsky.feed.post&rkey=bar')

  @patch.object(util.session, 'get')
  def test_from_as1_to_strong_ref_client_value_true(self, mock_get):
    record = {
      'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
      'cid': 'sydddddd',
      'value': {'x': 'y'},
    }
    mock_get.return_value = requests_response(record)

    self.assertEqual(record, from_as1_to_strong_ref({
      'url': 'https://bsky.app/profile/did:fo:o/post/bar',
    }, client=self.bs.client, value=True))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Afo%3Ao&collection=app.bsky.feed.post&rkey=bar')

  @patch.object(util.session, 'get')
  def test_from_as1_to_strong_ref_client_resolve_handle_to_did(self, mock_get):
    mock_get.side_effect = [
      # resolveHandle
      requests_response({'did': 'did:al:ice'}),
      # getRecord
      requests_response({
        'cid': 'sydddddd',
        'uri': 'at://did:fo:o/x.y.z/a',
        'value': {},
      }),
    ]

    self.assertEqual({
      'cid': 'sydddddd',
      'uri': 'at://did:fo:o/x.y.z/a',
    }, from_as1_to_strong_ref({
      'url': 'https://bsky.app/profile/foo.com/post/bar',
      'cid': 'sydddddd',
    }, client=self.bs.client))

    self.assert_call(mock_get, 'com.atproto.identity.resolveHandle?handle=foo.com')
    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=bar')

  @patch.object(util.session, 'get')
  def test_from_as1_to_strong_ref_validate_false(self, mock_get):
    for obj, expected in (
        ('https://foo/bar', {'uri': 'https://foo/bar'}),
        ({'id': 'https://foo/bar'}, {'uri': 'https://foo/bar'}),
        ({'url': 'https://foo/bar'}, {'uri': 'https://foo/bar'}),
        ('at://f.oo/b.ar.xY/baz', {'uri': 'at://f.oo/b.ar.xY/baz', 'cid': ''}),
    ):
      with self.subTest(obj=obj):
        self.assertEqual(expected, from_as1_to_strong_ref(obj, validate=False))

    self.assertEqual({'uri': 'https://foo/bar'}, from_as1_to_strong_ref(
      'https://foo/bar', client=self.bs.client, validate=False))
    mock_get.assert_not_called()

  @patch.object(util.session, 'get', return_value=requests_response(status=404))
  def test_from_as1_to_strong_ref_raise(self, mock_get):
    with self.assertRaises(ValueError):
      from_as1_to_strong_ref({'id': 'ftp://foo/bar'},
                             client=self.bs.client, raise_=True)

    with self.assertRaises(ValueError):
      from_as1_to_strong_ref({'id': 'at://did:fo:o/x.y.z/a'},
                             client=self.bs.client, raise_=True)

  def test_from_as1_missing_objectType_or_verb(self):
    for obj in [
        {'content': 'foo'},
        {'objectType': 'activity', 'content': 'foo'},
    ]:
      with self.subTest(obj=obj):
        with self.assertRaises(ValueError):
          self.from_as1(obj)

  def test_from_as1_unsupported_out_type(self):
    with self.assertRaises(ValueError):
      self.from_as1({'objectType': 'image'}, out_type='foo')  # no matching objectType

    with self.assertRaises(ValueError):
      self.from_as1({'objectType': 'person'}, out_type='foo')  # mismatched out_type

  def test_from_as1_post(self):
    self.assert_equals(POST_BSKY, self.from_as1(POST_AS))

  def test_from_as1_post_out_type_postView(self):
    expected = copy.deepcopy(POST_VIEW_BSKY)
    got = self.from_as1(POST_AS, out_type='app.bsky.feed.defs#postView')
    expected['record']['fooOriginalUrl'] = 'https://bsky.app/profile/did:al:ice/post/tid'
    self.assert_equals(expected, got)

  def test_from_as1_post_proxy_links(self):
    self.assert_equals({
      **POST_BSKY,
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://inst/note',
          'rel': 'canonical',
          'mediaType': 'application/activity+json',
        }, {
          'href': 'nostr:nevent123',
          'rel': 'alternate',
        }],
      },
    }, self.from_as1({
      **POST_AS,
      'object': {
        **POST_AS['object'],
        'url': [POST_AS['object']['url'], {
          'value': 'https://inst/note',
          'rel': 'canonical',
          'mimeType': 'application/activity+json',
        }, {
          'value': 'nostr:nevent123',
          'rel': 'alternate',
        }],
      },
    }))

  def test_from_as1_actor_proxy_links(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://inst/alice',
          'rel': 'canonical',
          'mediaType': 'application/activity+json',
        }],
      },
    }, self.from_as1({
      **ACTOR_AS,
      'url': ['https://alice.com/', {
        'value': 'https://inst/alice',
        'rel': 'canonical',
        'mimeType': 'application/activity+json',
      }],
    }))

  def test_from_as1_actor_proxy_link_isnt_website(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'did:web:alice.com',
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{'href': 'https://inst/alice', 'rel': 'canonical'}],
      },
    }, self.from_as1({
      **ACTOR_AS,
      'url': {'value': 'https://inst/alice', 'rel': 'canonical'},
    }))

  def test_from_as1_actor_html_proxy_link_is_website(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://alice.com/',
          'rel': 'canonical',
          'mediaType': 'text/html',
        }],
      },
    }, self.from_as1({
      **ACTOR_AS,
      'url': {
        'value': 'https://alice.com/',
        'rel': 'canonical',
        'mimeType': 'text/html',
      },
    }))

  def test_to_as1_post_feed_view(self):
    self.assert_equals(POST_AUTHOR_PROFILE_AS['object'], to_as1(POST_FEED_VIEW_BSKY))

  def test_from_as1_post_out_type_feedViewPost(self):
    got = self.from_as1(POST_AUTHOR_AS, out_type='app.bsky.feed.defs#feedViewPost')
    self.assert_equals(POST_FEED_VIEW_BSKY, got)

  def test_from_as1_post_with_author(self):
    expected = copy.deepcopy(POST_AUTHOR_BSKY)
    got = self.from_as1(POST_AUTHOR_AS, out_type='app.bsky.feed.defs#postView')
    self.assert_equals(expected, got)

  def test_from_as1_post_html_skips_tag_indices(self):
    post_as = copy.deepcopy(POST_AS)
    post_as['object'].update({
      'content': '<em>some html</em>',
      'content_is_html': True,
      # not set because content is HTML
      # 'tags': [TAG_LINK],
    })

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '_some html_',
      'fooOriginalText': '<em>some html</em>',
      'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, self.from_as1(post_as))

  def test_from_as1_post_without_tag_indices(self):
    post_as = copy.deepcopy(POST_AS)
    post_as['object']['tags'] = [{
      'url': 'http://my/link',
    }]

    # no facet
    self.assert_equals(POST_BSKY, self.from_as1(post_as))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=15)
  def test_from_as1_post_truncate_adds_link_embed(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'more than […]',
      'fooOriginalText': 'more than ten chars long',
      'fooOriginalUrl': 'http://my.inst/post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'description': '',
          'title': 'Original post on my.inst',
          'uri': 'http://my.inst/post',
        },
      },
    }, self.from_as1({
      'objectType': 'note',
      'url': 'http://my.inst/post',
      'content': 'more than ten chars long',
    }))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=15)
  def test_from_as1_post_truncate_omit_link_no_embed(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'more than […]',
      'fooOriginalText': 'more than ten chars long',
      'fooOriginalUrl': 'http://my.inst/post',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'url': 'http://my.inst/post',
      'content': 'more than ten chars long',
    }, include_link=OMIT_LINK))

  def test_from_as1_post_include_link_adds_link_embed(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'short',
      'fooOriginalText': 'short',
      'fooOriginalUrl': 'http://my.inst/post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'description': '',
          'title': 'Original post on my.inst',
          'uri': 'http://my.inst/post',
        },
      },
    }, self.from_as1({
      'objectType': 'note',
      'url': 'http://my.inst/post',
      'content': 'short',
    }, include_link=INCLUDE_LINK))

  def test_from_as1_post_with_images_include_link_puts_original_post_link_in_text(self):
    self.assert_equals({
      **POST_BSKY_IMAGES,
      'text': 'hello\n\n[Original post on my.inst]',
      'fooOriginalText': 'hello',
      'fooOriginalUrl': 'http://my.inst/post',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 5,
          'byteEnd': 33,
        },
      }],
    }, self.from_as1({
      **POST_AS_IMAGES['object'],
      'content': 'hello',
      'url': 'http://my.inst/post',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}, include_link=INCLUDE_LINK))

  def test_from_as1_post_with_link_attachment_include_link_puts_original_post_link_in_text(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'hello\n\n[Original post on my.inst]',
      'fooOriginalText': 'hello',
      'fooOriginalUrl': 'http://my.inst/post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'description': '',
          'title': 'a link',
          'uri': 'http://other/link',
        },
      },
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 5,
          'byteEnd': 33,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'url': 'http://my.inst/post',
      'content': 'hello',
      'attachments': [{
        'objectType': 'link',
        'url': 'http://other/link',
        'displayName': 'a link',
      }],
    }, include_link=INCLUDE_LINK))

  def test_from_as1_post_truncate_full_length(self):
    # check that we use the app.bsky.feed.post limit, not app.bsky.actor.profile's
    # https://github.com/snarfed/bridgy-fed/issues/1128
    content = 'Das #BSW spricht den ganzen Tag von Frieden und Diplomatie. Beide Seiten anhören angeblich. Aber wenn das Opfer des illegalen Angriffskriegs was zu sagen hat, dann verlasssen sie aus Protest den Saal? Deutlicher kann man nicht machen, dass man möchte, dass der Angreifer gewinnt.'
    self.assert_equals(content, self.from_as1({
      'objectType': 'note',
      'url': 'http://my.inst/post',
      'content': content,
    })['text'])

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=45)
  def test_from_as1_post_with_images_truncated_puts_original_post_link_in_text(self):
    content = 'hello hello hello hello hello hello hello hello hello'
    self.assert_equals({
      **POST_BSKY_IMAGES,
      'text': 'hello hello […] \n\n[Original post on my.inst]',
      'fooOriginalText': content,
      'fooOriginalUrl': 'http://my.inst/post',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 18,
          'byteEnd': 46,
        },
      }],
    }, self.from_as1({
      **POST_AS_IMAGES['object'],
      'content': content,
      'url': 'http://my.inst/post',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=51)
  def test_from_as1_post_with_images_video_truncated_original_post_link_in_text(self):
    content = 'lots of text adding up to longer than fifty one characters ok ok'
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    self.assert_equals({
      **POST_BSKY_VIDEO,
      'text': 'lots of text […] \n\n[Original post on my.inst]',
      'fooOriginalText': content,
      'fooOriginalUrl': 'http://my.inst/post',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 19,
          'byteEnd': 47,
        },
      }],
    }, self.from_as1({
      **POST_AS_IMAGES['object'],
      **POST_AS_VIDEO['object'],
      'content': content,
      'url': 'http://my.inst/post',
    }, blobs=blobs))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=40)
  def test_from_as1_post_with_images_removes_facets_beyond_truncation(self):
    content = 'hello <a href="http://foo">link</a> goodbye goodbye goodbye goodbye'
    self.assert_equals({
      **POST_BSKY_IMAGES,
      'text': 'hello […] \n\n[Original post on my.inst]',
      'fooOriginalText': content,
      'fooOriginalUrl': 'http://my.inst/post',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 12,
          'byteEnd': 40,
        },
      }],
    }, self.from_as1({
      **POST_AS_IMAGES['object'],
      'content': content,
      'url': 'http://my.inst/post',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=40)
  def test_from_as1_post_with_images_truncates_facet_that_overlaps_truncation(self):
    content = '<a href="http://foo">hello link text</a> goodbye goodbye goodbye goodbye'
    self.assert_equals({
      **POST_BSKY_IMAGES,
      'text': 'hello […] \n\n[Original post on my.inst]',
      'fooOriginalText': content,
      'fooOriginalUrl': 'http://my.inst/post',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.inst/post',
        }],
        'index': {
          'byteStart': 12,
          'byteEnd': 40,
        },
      }, {
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://foo',
        }],
        'index': {
          'byteStart': 0,
          'byteEnd': 5,
        },
      }],
    }, self.from_as1({
      **POST_AS_IMAGES['object'],
      'content': content,
      'url': 'http://my.inst/post',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=30)
  def test_from_as1_post_truncate_content_contains_ellipsis_keeps_facets(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo […] bar my.org/x word […]',
      'fooOriginalText': 'foo […] bar http://my.org/x word word word',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://my.org/x',
        }],
        'index': {
          'byteStart': 14,
          'byteEnd': 22,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo […] bar http://my.org/x word word word',
      'content_is_html': False,
      'tags': [{
        'objectType': 'link',
        'url': 'http://my.org/x',
      }],
    }))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=15)
  def test_from_as1_post_truncate_fallback_to_id_if_no_url(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'more than […]',
      'fooOriginalText': 'more than ten chars long',
      'fooOriginalUrl': 'http://my.inst/post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'description': '',
          'title': 'Original post on my.inst',
          'uri': 'http://my.inst/post',
        },
      },
    }, self.from_as1({
      'objectType': 'note',
      'id': 'http://my.inst/post',
      'content': 'more than ten chars long',
    }))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=20)
  def test_from_as1_post_truncate_non_delimited_language(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '特定の分野 で面白い動画の数は有 […]',
      'langs': ['ja'],
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'content': '特定の分野 で面白い動画の数は有限なので幾つか試聴すれば消費し切',
      'contentMap': {'ja': '特定の分野 で面白い動画の数は有限なので幾つか試聴すれば消費し切'},
    }), ignore=['fooOriginalText', 'fooOriginalUrl'])

  def test_from_as1_post_preserve_whitespace_plain_text(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'hello\n  there\n\nok',
      'fooOriginalText': 'hello\n  there\n\nok',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'hello\n  there\n\nok',
    }))

  def test_from_as1_post_content_html(self):
    self.assertEqual({
      '$type': 'app.bsky.feed.post',
      'text': 'Some\n_HTML_\n\nok?',
      'fooOriginalText': '<p>Some <br> <em>HTML</em></p>  ok?',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'content': '<p>Some <br> <em>HTML</em></p>  ok?',
    }))

  def test_from_as1_post_preserve_whitespace_html(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'hello\n\n  there\n\nok',
      'fooOriginalText': '<p>hello</p>  there<br><br>ok',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'content': '<p>hello</p>  there<br><br>ok',
    }))

  def test_from_as1_tag_without_url(self):
    self.assert_equals(POST_BSKY, self.from_as1({
      **POST_AS,
      'tags': [{'objectType': 'mention'}],
    }))

  def test_from_as1_tag_mention_did(self):
    self.assert_equals(POST_BSKY_FACET_MENTION, self.from_as1(NOTE_AS_TAG_MENTION_DID))

  def test_from_as1_tag_mention_did_not_in_content(self):
    self.assert_equals(POST_BSKY, self.from_as1({
      **POST_AS['object'],
      'tags': [TAG_MENTION_DID],
    }))

  def test_from_as1_tag_mention_url(self):
    self.assert_equals(POST_BSKY_FACET_MENTION, self.from_as1(NOTE_AS_TAG_MENTION_URL))

  def test_from_as1_tag_mention_domain(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo @bsky.brid.gy bar',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'index': {'byteStart': 4, 'byteEnd': 17},
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'https://bsky.brid.gy/',
        }],
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo <a href="https://bsky.brid.gy/">@bsky.brid.gy</a> bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'bsky.brid.gy',
        'displayName': '@bsky.brid.gy@bsky.brid.gy',
      }],
    }), ignore=['createdAt', 'fooOriginalText', 'fooOriginalUrl'])

  def test_from_as1_tag_mention_url_not_in_content(self):
    self.assert_equals(POST_BSKY, self.from_as1({
      **POST_AS['object'],
      'tags': [TAG_MENTION_URL],
    }))

  # resolveHandle
  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:foo',
  }))
  def test_from_as1_tag_mention_url_html_link(self, _):
    content = 'foo <a href="https://bsky.app/profile/you.com">@you.com</a> bar'
    self.assert_equals({
      **POST_BSKY_FACET_MENTION,
      'fooOriginalText': content,
      'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
    }, self.from_as1({
      **POST_AS['object'],
      'content': content,
    }, client=self.bs), ignore=['createdAt'])

  # resolveHandle
  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:foo',
  }))
  def test_from_as1_tag_mention_url_html_link_space(self, _):
    content = 'foo<a href="https://bsky.app/profile/you.com"> @you.com</a> bar'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo @you.com bar',
      'fooOriginalText': content,
      'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#mention',
          'did': 'did:plc:foo',
        }],
        'index': {
          'byteStart': 3,
          'byteEnd': 12,
        },
      }],
    }, self.from_as1({
      **POST_AS['object'],
      'content': content,
    }, client=self.bs), ignore=['createdAt'])

  # resolveHandle
  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:foo',
  }))
  def test_from_as1_bare_mention(self, mock_get):
    content = 'foo @you.com bar'
    self.assert_equals({
      **POST_BSKY_FACET_MENTION,
      'fooOriginalText': content,
      'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
    }, self.from_as1({
      **POST_AS['object'],
      'content': content,
    }, client=self.bs), ignore=['createdAt'])

    self.assert_call(mock_get, 'com.atproto.identity.resolveHandle?handle=you.com')

  # resolveHandle
  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:foo',
  }))
  def test_from_as1_bare_mention_in_link(self, _):
    content = 'foo <a href="https://a.link/...">@you.com bar</a>'
    expected = {
      '$type': 'app.bsky.feed.post',
      'text': 'foo @you.com bar',
      'fooOriginalText': content,
      'fooOriginalUrl': 'https://bsky.app/profile/did:al:ice/post/tid',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'https://a.link/...',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 16,
        },
      }],
    }
    self.assert_equals(expected, self.from_as1({
      **POST_AS['object'],
      'content': content,
    }, client=self.bs), ignore=['createdAt'])

  def test_from_as1_tag_hashtag(self):
    self.assert_equals(POST_BSKY_FACET_HASHTAG, self.from_as1(NOTE_AS_TAG_HASHTAG))

  def test_from_as1_tag_hashtag_guess_index(self):
    note = copy.deepcopy(NOTE_AS_TAG_HASHTAG)
    del note['tags'][0]['startIndex']
    del note['tags'][0]['length']
    del note['tags'][0]['objectType']

    expected = copy.deepcopy(POST_BSKY_FACET_HASHTAG)
    expected['facets'][0]['index']['byteStart'] = 4
    self.assert_equals(expected, self.from_as1(note))

  def test_from_as1_tag_hashtag_html_content_guess_index(self):
    content = '<p>foo <a class="p-category">#hache-☕</a> bar</p>'

    note = copy.deepcopy(NOTE_AS_TAG_HASHTAG)
    note['content'] = content
    del note['tags'][0]['startIndex']
    del note['tags'][0]['length']

    expected = copy.deepcopy(POST_BSKY_FACET_HASHTAG)
    expected['fooOriginalText'] = content
    expected['facets'][0]['index']['byteStart'] = 4
    self.assert_equals(expected, self.from_as1(note))

  def test_from_as1_tag_hashtag_guess_index_case_insensitive(self):
    content = '<p>You can ignore this <a href="https://darkfriend.social/tags/TuneTuesday" class="mention hashtag" rel="tag">#<span>TuneTuesday</span></a> post</p>'

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'You can ignore this #TuneTuesday post',
      'fooOriginalText': content,
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'tunetuesday',
        }],
        'index': {
          'byteStart': 20,
          'byteEnd': 32,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{'displayName': '#tunetuesday'}],
    }))

  def test_from_as1_tag_hashtag_guess_index_punctuation(self):
    content = '<p>Another .<a href="https://darkfriend.social/tags/tunetuesday" class="mention hashtag" rel="tag">#<span>tunetuesday</span></a>! post</p>'

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'Another .#tunetuesday! post',
      'fooOriginalText': content,
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'tunetuesday',
        }],
        'index': {
          'byteStart': 9,
          'byteEnd': 21,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{'displayName': '#tunetuesday'}],
    }))

  def test_from_as1_tag_hashtag_not_in_content(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo bar',
      'tags': ['hache-☕'],
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'foo bar',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'hache-☕',
      }],
    }))

  def test_from_as1_too_many_hashtags(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo bar',
      'tags': ['1', '2', '3', '4', '5', '6', '7', '8'],
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'foo bar',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [
        {'objectType': 'hashtag', 'displayName': '1'},
        {'objectType': 'hashtag', 'displayName': '2'},
        {'objectType': 'hashtag', 'displayName': '3'},
        {'objectType': 'hashtag', 'displayName': '4'},
        {'objectType': 'hashtag', 'displayName': '5'},
        {'objectType': 'hashtag', 'displayName': '6'},
        {'objectType': 'hashtag', 'displayName': '7'},
        {'objectType': 'hashtag', 'displayName': '8'},
        {'objectType': 'hashtag', 'displayName': '9'},
        {'objectType': 'hashtag', 'displayName': '10'},
      ],
    }))

  def test_hashtag_too_long(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo bar',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'foo bar',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'A234567890B234567890C234567890D234567890E234567890F234567890G123456',
      }],
    }))

  def test_from_as1_tag_mention_guess_index(self):
    self.assert_equals(POST_BSKY_FACET_MENTION, self.from_as1({
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'https://bsky.app/profile/did:plc:foo',
        'displayName': 'you.com',
      }],
    }))

  def test_from_as1_tag_mention_no_displayName(self):
    self.assertNotIn('facets', self.from_as1({
      'objectType': 'note',
      'content': 'foo @you.com bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'https://bsky.app/profile/did:plc:foo',
      }],
    }))

  def test_from_as1_tag_mention_html_content_guess_index(self):
    content = '<p>foo <a href="https://bsky.app/profile/did:plc:foo">@you.com</a> bar</p>'
    self.assert_equals({
      **POST_BSKY_FACET_MENTION,
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{
        'objectType': 'mention',
        'url': 'https://bsky.app/profile/did:plc:foo',
        'displayName': 'you.com',
      }],
    }))

  def test_from_as1_tag_mention_display_name_server_html_content_guess_index(self):
    content = '<p>foo <a href="https://bsky.app/profile/did:plc:foo">@you.com</a> bar</p>'
    self.assert_equals({
      **POST_BSKY_FACET_MENTION,
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{
        'objectType': 'mention',
        'url': 'https://bsky.app/profile/did:plc:foo',
        'displayName': '@you.com@server.foo',
      }],
    }))

  def test_from_as1_tag_mention_at_char_html_content_guess_index(self):
    content = '<p>foo <a href="https://bsky.app/...">@you.com</a> bar</p>'

    note = copy.deepcopy(NOTE_AS_TAG_MENTION_URL)
    note['content'] = content
    note['tags'][0]['displayName'] = '@you.com'
    del note['tags'][0]['startIndex']
    del note['tags'][0]['length']
    self.assert_equals({
      **POST_BSKY_FACET_MENTION,
      'fooOriginalText': '<p>foo <a href="https://bsky.app/...">@you.com</a> bar</p>',
    }, self.from_as1(note))

  def test_from_as1_tag_mention_at_beginning(self):
    content = '<p><span class="h-card" translate="no"><a href="https://bsky.app/profile/did:plc:foo" class="u-url mention">@<span>shreyanjain.net</span></a></span> hello there</p>'

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': '@shreyanjain.net hello there',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#mention',
          'did': 'did:plc:foo',
        }],
        'index': {
          'byteStart': 0,
          'byteEnd': 16,
        },
      }],
    }, self.from_as1({
      'objectType' : 'note',
      'content' : content,
      'tags' : [{
        'objectType': 'mention',
        'displayName': '@shreyanjain.net@bsky.brid.gy',
        'url': 'did:plc:foo',
      }],
    }))

  def test_from_as1_tag_mention_not_bluesky(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo bar',
      'fooOriginalText': 'foo bar',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'objectType': 'mention',
        'url': 'http://something/else',
      }],
    }))

  def test_from_as1_drop_tag_with_start_past_content_length(self):
    note = copy.deepcopy(NOTE_AS_TAG_HASHTAG)
    note['tags'][0]['startIndex'] = len(note['content']) + 2
    note['tags'].append({
      'objectType': 'hashtag',
      'displayName': 'orig',
    })

    expected = {
      **POST_BSKY_FACET_HASHTAG,
      'tags': ['hache-☕', 'orig'],
    }
    del expected['facets']
    self.assert_equals(expected, self.from_as1(note))

  def test_from_as1_trim_tag_with_end_past_content_length(self):
    note = copy.deepcopy(NOTE_AS_TAG_HASHTAG)
    expected = copy.deepcopy(POST_BSKY_FACET_HASHTAG)
    note['tags'][0]['length'] = 50
    expected['facets'][0]['index']['byteEnd'] = 18
    self.assert_equals(expected, self.from_as1(note))

  def test_from_as1_tag_name_too_long(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'abc',
      'fooOriginalText': 'abc',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'abc',
      'tags': [{
        'displayName': '#A123456789B123456789C123456789C123456789D123456789E123456789F123456789G12345',
        'startIndex': 1,
        'length': 1,
      }]
    }))

  def test_from_as1_html_link(self):
    content = 'foo <a href="http://post">ba]r</a> baz'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo ba]r baz',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://post',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_html_link_existing_tag_without_indices(self):
    content = 'foo <a href="http://post">ba]r</a> baz'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo ba]r baz',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://post',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo <a href="http://post">ba]r</a> baz',
      'tags': [{
        'displayName': 'ba]r',
        'objectType': 'link',
        'url': 'http://post',
      }],
    }))

  def test_from_as1_html_link_with_url_as_text(self):
    content = 'foo <a href="http://post">http://post</a> baz'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo post baz',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://post',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_html_link_url_text_shortened(self):
    content = 'a <a href="https://example.com/a/very/long/path?q=1">https://example.com/a/very/long/path?q=1</a> b <a href="http://x.example/">http://x.example/</a> c <a href="http://tag.example/foo">#foo</a>'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'a example.com/a/very/long/… b x.example/ c #foo',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'https://example.com/a/very/long/path?q=1',
        }],
        'index': {'byteStart': 2, 'byteEnd': 29},
      }, {
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://x.example/',
        }],
        'index': {'byteStart': 32, 'byteEnd': 42},
      }, {
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'foo',
        }],
        'index': {'byteStart': 45, 'byteEnd': 49},
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_html_link_url_text_no_host(self):
    content = 'a <a href="https://example.com/">https:///foo</a> b'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'a https:///foo b',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'https://example.com/',
        }],
        'index': {'byteStart': 2, 'byteEnd': 14},
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_html_markdown_link(self):
    # HTML with a markdown-like structure; we parse the real <a> link correctly
    content = 'foo [http://bar](<a href="http://post">baz</a>) biff'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo [http://bar](baz) biff',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://post',
        }],
        'index': {'byteStart': 17, 'byteEnd': 20},
      }],
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_escape_markdown_chars(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo [bar] baz',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://ba/z',
        }],
        'index': {'byteStart': 10, 'byteEnd': 13},
      }],
      'fooOriginalText': 'foo [bar] <a href="http://ba/z">baz</a>',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo [bar] <a href="http://ba/z">baz</a>',
    }))

  def test_from_as1_html_link_url_with_parens(self):
    content = 'spooky <a href="http://foo/bar+(Main+Title).mp3">http://foo/bar+(Main+Title).mp3</a>'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'spooky foo/bar+(Main+Ti…',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://foo/bar+(Main+Title).mp3',
        }],
        'index': {
          'byteStart': 7,
          'byteEnd': 26,
        },
      }],
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  def test_from_as1_html_link_bad_url(self):
    content = 'foo <a href="http://not\na\nurl">bar</a> baz'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo bar baz',
      'fooOriginalText': content,
      # no #link facet
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  @patch.dict(LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
              maxGraphemes=12)
  def test_from_as1_html_omit_link_facet_after_truncation(self):
    content = 'foo bar <a href="http://post">baaaaaaaz</a>'
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo bar […]',
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
    }))

  # resolveHandle
  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:you',
  }))
  def test_from_as1_link_mention_hashtag(self, mock_get):
    content = 'foo <a href="...">#hache-☕</a> <a href="http://post">bar</a> foo <a href="https://bsky.app/profile/you.com">@you.com</a> baz'

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo #hache-☕ bar foo @you.com baz',
      'fooOriginalText': content,
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'hache-☕',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 14,
        },
      }, {
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://post',
        }],
        'index': {
          'byteStart': 15,
          'byteEnd': 18,
        },
      }, {
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#mention',
          'did': 'did:plc:you',
        }],
        'index': {
          'byteStart': 23,
          'byteEnd': 31,
        },
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'hache-☕',
      }],
    }, client=self.bs))

    self.assert_call(mock_get, 'com.atproto.identity.resolveHandle?handle=you.com')

  @patch.object(util.session, 'get', return_value=requests_response(status=404))
  def test_from_as1_link_mention_unresolved(self, mock_get):
    content = 'foo <a href="https://instance.name/@you">@you.com</a> baz'

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'foo @you.com baz',
      'fooOriginalText': content,
    }, self.from_as1({
      'objectType': 'note',
      'content': content,
      'tags': [{
        'objectType': 'mention',
        'displayName': '@you.com',
      }],
    }, client=self.bs))

    self.assert_call(mock_get, 'com.atproto.identity.resolveHandle?handle=you.com')

  def test_from_as1_hashtag_special_chars(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': '',
      'tags': ['a**b('],
    }, from_as1({
      'objectType': 'note',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'a**b(',
      }],
    }))

  def test_from_as1_post_with_image(self):
    expected = copy.deepcopy(POST_BSKY_IMAGES)
    del expected['embed']
    self.assert_equals(expected, self.from_as1(POST_AS_IMAGES))

  def test_from_as1_post_with_image_blobs(self):
    expected = copy.deepcopy(POST_BSKY_IMAGES)
    expected['embed']['images'][0]['image'] = BLOB
    self.assert_equals(expected, self.from_as1(
      POST_AS_IMAGES, blobs={NEW_BLOB_URL: BLOB}))

  def test_from_as1_post_with_image_blobs_as1_dimensions(self):
    obj = copy.deepcopy(POST_AS_IMAGES)
    obj['object']['image'][0].update({'width': 123, 'height': 456})
    expected = copy.deepcopy(POST_BSKY_IMAGES)
    expected['embed']['images'][0].update({
      'image': BLOB,
      'aspectRatio': {'width': 123, 'height': 456},
    })
    self.assert_equals(expected, self.from_as1(obj, blobs={NEW_BLOB_URL: BLOB}))

  def test_from_as1_post_with_image_blobs_aspects_override_as1_dimensions(self):
    obj = copy.deepcopy(POST_AS_IMAGES)
    obj['object']['image'][0].update({'width': 123, 'height': 456})
    expected = copy.deepcopy(POST_BSKY_IMAGES)
    expected['embed']['images'][0].update({
      'image': BLOB,
      'aspectRatio': {'width': 7, 'height': 8},
    })
    self.assert_equals(expected, self.from_as1(
      obj, blobs={NEW_BLOB_URL: BLOB}, aspects={NEW_BLOB_URL: (7, 8)}))

  def test_from_as1_post_with_image_subset_of_blobs(self):
    expected = copy.deepcopy(POST_BSKY_IMAGES)
    expected['embed']['images'][0]['image'] = BLOB
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.images',
        'images': [{
          '$type': 'app.bsky.embed.images#image',
          'alt': '',
          'image': NEW_BLOB,
        }],
      },
    }, self.from_as1({
      'objectType': 'note',
      'image': ['http://pic/1', NEW_BLOB_URL],
    }, blobs={NEW_BLOB_URL: NEW_BLOB}))

  def test_from_as1_post_with_video(self):
    expected = copy.deepcopy(POST_BSKY_VIDEO)
    expected['embed'] = {
      '$type': 'app.bsky.embed.external',
      'external': {
        '$type': 'app.bsky.embed.external#external',
        'description': '',
        'title': '[Video] Original post on bsky.app',
        'uri': 'https://bsky.app/profile/did:al:ice/post/tid'
      }
    }
    self.assert_equals(expected, self.from_as1(POST_AS_VIDEO))

  def test_from_as1_post_with_video_blobs(self):
    expected = copy.deepcopy(POST_BSKY_VIDEO)
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    self.assert_equals(expected, self.from_as1(POST_AS_VIDEO, blobs=blobs))

  def test_from_as1_post_with_video_blobs_cid_instance(self):
    cid = CID.decode(NEW_BLOB['ref']['$link'])
    expected = copy.deepcopy(POST_BSKY_VIDEO)
    expected['embed']['video']['ref'] = cid
    blobs = {NEW_BLOB_URL: {
      **NEW_BLOB,
      'ref': cid,
      'mimeType': 'video/mp4',
    }}
    self.assert_equals(expected, self.from_as1(POST_AS_VIDEO, blobs=blobs))

  def test_from_as1_post_with_video_blobs_aspect(self):
    expected = copy.deepcopy(POST_BSKY_VIDEO)
    expected['embed']['aspectRatio'] = {'width': 123, 'height': 456}
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    aspects = {NEW_BLOB_URL: (123, 456)}
    self.assert_equals(expected, self.from_as1(POST_AS_VIDEO, blobs=blobs,
                                               aspects=aspects))

  def test_from_as1_post_with_video_blobs_as1_dimensions(self):
    obj = copy.deepcopy(POST_AS_VIDEO)
    obj['object']['attachments'][0]['stream'].update({'width': 123, 'height': 456})
    expected = copy.deepcopy(POST_BSKY_VIDEO)
    expected['embed']['aspectRatio'] = {'width': 123, 'height': 456}
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    self.assert_equals(expected, self.from_as1(obj, blobs=blobs))

  def test_from_as1_post_with_image_blobs_multiple_spark_grain(self):
    self.assert_equals([
      POST_BSKY_IMAGES,
      POST_SPARK_IMAGES,
      GRAIN_GALLERY,
      GRAIN_PHOTO,
      GRAIN_ITEM,
    ], self.from_as1(POST_AS_IMAGES, blobs={NEW_BLOB_URL: NEW_BLOB}, multiple=True))

  def test_from_as1_post_with_image_blobs_multiple_spark_grain_proxy_links(self):
    obj = copy.deepcopy(POST_AS_IMAGES)
    obj['object']['url'] = [obj['object']['url'], {
      'value': 'nostr:nevent123',
      'rel': 'canonical',
    }]
    meta_links = {
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{'href': 'nostr:nevent123', 'rel': 'canonical'}],
      },
    }
    self.assert_equals([
      {**POST_BSKY_IMAGES, **meta_links},
      {**POST_SPARK_IMAGES, **meta_links},
      {**GRAIN_GALLERY, **meta_links},
      GRAIN_PHOTO,
      GRAIN_ITEM,
    ], self.from_as1(obj, blobs={NEW_BLOB_URL: NEW_BLOB}, multiple=True))

  def test_from_as1_post_with_image_also_in_attachments_multiple_spark(self):
    # eg from as2.to_as1
    obj = copy.deepcopy(POST_AS_IMAGES)
    obj['object']['attachments'] = [{
      **obj['object']['image'][0],
      'objectType': 'image',
    }]
    self.assert_equals([
      POST_BSKY_IMAGES,
      POST_SPARK_IMAGES,
      GRAIN_GALLERY,
      GRAIN_PHOTO,
      GRAIN_ITEM,
    ], self.from_as1(obj, blobs={NEW_BLOB_URL: NEW_BLOB}, multiple=True))

  def test_from_as1_post_with_video_blobs_multiple_spark(self):
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    self.assert_equals([POST_BSKY_VIDEO, POST_SPARK_VIDEO], self.from_as1(
      POST_AS_VIDEO, blobs=blobs, multiple=True))

  def test_from_as1_post_with_gallery_blobs_multiple_spark_grain(self):
    blobs = {url: NEW_BLOB for url in GALLERY_URLS}
    self.assert_equals([POST_BSKY_GALLERY, {
      **POST_SPARK,
      'media': {
        '$type': 'so.sprk.media.images',
        'images': [{
          'alt': '',
          'image': NEW_BLOB,
          'aspectRatio': {'width': 1, 'height': 1},
        } for _ in GALLERY_URLS],
      },
    }, GRAIN_GALLERY] + [
      {**GRAIN_PHOTO, 'alt': ''} for _ in GALLERY_URLS
    ] + [
      {**GRAIN_ITEM, 'position': i} for i in range(len(GALLERY_URLS))
    ], self.from_as1(POST_AS_GALLERY, blobs=blobs, multiple=True))

  def test_from_as1_post_to_grain_gallery(self):
    self.assert_equals({
      '$type': 'social.grain.gallery',
      'title': 'My title',
      'description': 'foo #bar',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'bar',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': 'graphic-media'}],
      },
      'createdAt': '2007-07-07T03:04:05.000Z',
      'fooOriginalText': 'foo #bar',
    }, self.from_as1({
      'objectType': 'note',
      'displayName': 'My title',
      'content': 'foo #bar',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': '#bar',
        'startIndex': 4,
        'length': 4,
      }],
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'my alt text',
        'width': 3,
        'height': 4,
      }],
      'sensitive': True,
      'published': '2007-07-07T03:04:05.000Z',
    }, out_type='social.grain.gallery', blobs={NEW_BLOB_URL: NEW_BLOB}))

  def test_from_as1_post_multiple_grain_gallery_multiple_photos(self):
    self.assert_equals([
      GRAIN_GALLERY,
      {**GRAIN_PHOTO, 'aspectRatio': {'width': 3, 'height': 4}},
      {**GRAIN_PHOTO, 'alt': 'other alt', 'photo': OLD_BLOB},
      GRAIN_ITEM,
      {**GRAIN_ITEM, 'position': 1},
    ], self.from_as1({
      **POST_AS['object'],
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'my alt text',
        'width': 3,
        'height': 4,
      }, {
        'url': 'http://other/pic',
        'displayName': 'other alt',
      }],
    }, multiple=True, blobs={
      NEW_BLOB_URL: NEW_BLOB,
      'http://other/pic': OLD_BLOB,
    })[2:])

  def test_from_as1_post_to_grain_gallery_no_media(self):
    for obj in POST_AS, POST_AS_IMAGES, POST_AS_VIDEO:
      with self.assertRaises(ValueError):
        self.from_as1(obj, out_type='social.grain.gallery')

  def test_from_as1_post_to_spark(self):
    self.assert_equals({
      '$type': 'so.sprk.feed.post',
      'caption': {
        'text': 'foo #bar',
        'facets': [{
          '$type': 'so.sprk.richtext.facet',
          'features': [{
            '$type': 'so.sprk.richtext.facet#tag',
            'tag': 'bar',
          }],
          'index': {
            'byteStart': 4,
            'byteEnd': 8,
          },
        }],
      },
      'media': {
        '$type': 'so.sprk.media.images',
        'images': [{
          'alt': 'my alt text',
          'image': NEW_BLOB,
          'aspectRatio': {'width': 3, 'height': 4},
        }],
      },
      'langs': ['en'],
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': 'graphic-media'}],
      },
      'tags': ['baz'],
      'createdAt': '2007-07-07T03:04:05.000Z',
      'fooOriginalText': 'foo #bar',
    }, self.from_as1({
      'objectType': 'note',
      'content': 'foo #bar',
      'contentMap': {'en': 'foo #bar'},
      'tags': [{
        'objectType': 'hashtag',
        'displayName': '#bar',
        'startIndex': 4,
        'length': 4,
      }, {
        'objectType': 'hashtag',
        'displayName': '#baz',
      }],
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'my alt text',
        'width': 3,
        'height': 4,
      }],
      'sensitive': True,
      'published': '2007-07-07T03:04:05.000Z',
    }, out_type='so.sprk.feed.post', blobs={NEW_BLOB_URL: NEW_BLOB}))

  def test_from_as1_post_multiple_no_spark_if_lossy(self):
    video = POST_AS_VIDEO['object']['attachments'][0]
    blobs = {
      NEW_BLOB_URL: NEW_BLOB,
      **{f'http://pic/{i}': NEW_BLOB for i in range(13)},
    }

    for name, obj in (
        ('image and video', {'image': [NEW_BLOB_URL], 'attachments': [video]}),
        ('image without blob', {'image': [NEW_BLOB_URL, 'http://no/blob']}),
        ('link', {'image': [NEW_BLOB_URL], 'attachments': [{
          'objectType': 'link',
          'url': 'http://a/link',
        }]}),
        ('audio', {'image': [NEW_BLOB_URL], 'attachments': [{
          'objectType': 'audio',
          'stream': {'url': 'http://a/udio'},
        }]}),
        ('two videos', {'attachments': [video, {
          'objectType': 'video',
          'stream': {'url': 'http://no/blob'},
        }]}),
        ('article', {'objectType': 'article', 'image': [NEW_BLOB_URL]}),
    ):
      with self.subTest(name):
        got = self.from_as1({'objectType': 'note', 'content': 'foo', **obj},
                            blobs=blobs, multiple=True)
        self.assertEqual(['app.bsky.feed.post'], [rec['$type'] for rec in got])

    # Grain galleries have no image limit
    got = self.from_as1({
      'objectType': 'note',
      'content': 'foo',
      'image': [f'http://pic/{i}' for i in range(13)],
    }, blobs=blobs, multiple=True)
    self.assertEqual(
      ['app.bsky.feed.post', 'social.grain.gallery']
        + ['social.grain.photo'] * 13 + ['social.grain.gallery.item'] * 13,
      [rec['$type'] for rec in got])

  def test_from_as1_post_to_spark_no_media(self):
    for obj in POST_AS, POST_AS_IMAGES:
      with self.assertRaises(ValueError):
        self.from_as1(obj, out_type='so.sprk.feed.post')

  def test_from_as1_reply_with_image_multiple_no_spark(self):
    reply = copy.deepcopy(REPLY_AS)
    reply['object']['image'] = POST_AS_IMAGES['object']['image']
    self.assert_equals([{
      **REPLY_BSKY_NO_CIDS,
      'embed': EMBED_IMAGES,
    }], self.from_as1(reply, blobs={NEW_BLOB_URL: NEW_BLOB}, multiple=True))

    with self.assertRaises(ValueError):
      self.from_as1(reply, blobs={NEW_BLOB_URL: NEW_BLOB},
                    out_type='so.sprk.feed.post')

  def test_from_as1_post_with_gallery(self):
    self.assert_equals(POST_BSKY, self.from_as1(POST_AS_GALLERY))

  def test_from_as1_post_with_gallery_blobs(self):
    blobs = {url: NEW_BLOB for url in GALLERY_URLS}
    self.assert_equals(POST_BSKY_GALLERY, self.from_as1(POST_AS_GALLERY, blobs=blobs))

  def test_from_as1_post_view_with_gallery(self):
    self.assert_equals({
      **POST_VIEW_BSKY,
      'record': POST_BSKY_GALLERY,
      'embed': EMBED_GALLERY_VIEW,
    }, self.from_as1(
      POST_AS_GALLERY,
      out_type='app.bsky.feed.defs#postView',
      blobs={url: NEW_BLOB for url in GALLERY_URLS},
    ))

  def test_from_as1_post_with_gallery_blobs_aspects(self):
    expected = copy.deepcopy(POST_BSKY_GALLERY)
    for item in expected['embed']['items']:
      item['aspectRatio'] = {'width': 123, 'height': 456}
    blobs = {url: NEW_BLOB for url in GALLERY_URLS}
    aspects = {url: (123, 456) for url in GALLERY_URLS}
    self.assert_equals(expected, self.from_as1(POST_AS_GALLERY, blobs=blobs,
                                               aspects=aspects))

  def test_from_as1_post_with_audio(self):
    expected = copy.deepcopy(POST_BSKY_AUDIO)
    self.assert_equals(expected, self.from_as1(POST_AS_AUDIO))

  def test_from_as1_post_view_with_image(self):
    expected = copy.deepcopy(POST_VIEW_BSKY_IMAGES)
    del expected['record']['embed']
    expected['record']['fooOriginalUrl'] = 'https://bsky.app/profile/did:al:ice/post/tid'
    got = self.from_as1(POST_AS_IMAGES, out_type='app.bsky.feed.defs#postView')
    self.assert_equals(expected, got)

  def test_from_as1_post_view_with_video(self):
    expected = copy.deepcopy(POST_VIEW_BSKY_VIDEO)
    expected['record']['fooOriginalUrl'] = 'https://bsky.app/profile/did:al:ice/post/tid'
    blobs = {NEW_BLOB_URL: {**NEW_BLOB, 'mimeType': 'video/mp4'}}
    got = self.from_as1(POST_AS_VIDEO, out_type='app.bsky.feed.defs#postView',
                        blobs=blobs)
    self.assert_equals(expected, got)

  def test_from_as1_object_vs_activity(self):
    obj = {
      'objectType': 'note',
      'content': 'foo',
    }
    activity = {
      'verb': 'post',
      'object': obj,
    }
    self.assert_equals(self.from_as1(obj), self.from_as1(activity))

  def test_from_as1_actor(self):
    expected = {
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }
    self.assert_equals(expected, self.from_as1(ACTOR_AS))
    self.assert_equals(expected, self.from_as1(
      ACTOR_AS, out_type='app.bsky.actor.profile'))

  def test_from_as1_actor_pronouns(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'pronouns': 'she/her',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, self.from_as1({**ACTOR_AS, 'pronouns': 'she/her'}))

  def test_from_as1_actor_blobs(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'avatar': BLOB,
    }, self.from_as1(ACTOR_AS, blobs={'https://alice.com/alice.jpg': BLOB}))

  def test_from_as1_actor_profileView(self):
    for type in ('app.bsky.actor.defs#profileView',
                 'app.bsky.actor.defs#profileViewBasic',
                 'app.bsky.actor.defs#profileViewDetailed',
                 ):
      self.assert_equals({
        **ACTOR_PROFILE_VIEW_BSKY,
        '$type': type,
      }, self.from_as1(ACTOR_AS, out_type=type))

  def test_from_as1_actor_service_bot_label(self):
    got = self.from_as1({**ACTOR_AS, 'objectType': 'service'})
    self.assert_equals({
      '$type': 'com.atproto.label.defs#selfLabels',
      'values': [{'val': BOT_LABEL}],
    }, got['labels'])

  def test_from_as1_actor_application_bot_label(self):
    got = self.from_as1({**ACTOR_AS, 'objectType': 'application'})
    self.assert_equals({
      '$type': 'com.atproto.label.defs#selfLabels',
      'values': [{'val': BOT_LABEL}],
    }, got['labels'])

  def test_from_as1_actor_profileView_service_bot_label(self):
    for out_type in ('app.bsky.actor.defs#profileView',
                     'app.bsky.actor.defs#profileViewBasic',
                     'app.bsky.actor.defs#profileViewDetailed',
                     ):
      got = self.from_as1({**ACTOR_AS, 'objectType': 'service'}, out_type=out_type)
      self.assert_equals([{'val': BOT_LABEL}], got['labels'], msg=out_type)

  def test_from_as1_actor_profileViewDetailed(self):
    got = self.from_as1(ACTOR_AS_FOLLOW_COLLECTIONS,
                        out_type='app.bsky.actor.defs#profileViewDetailed')
    self.assert_equals(ACTOR_PROFILE_VIEW_DETAILED_BSKY, got)

  def test_from_as1_actor_handle(self):
    for expected, fields in (
        ('', {}),
        ('fooey.bsky.social', {'username': 'fooey.bsky.social'}),
        ('fooey.com', {
          'username': 'fooey.com',
          'url': 'http://my/url',
          'id': 'tag:nope',
        }),
        ('foo.com', {'url': 'http://foo.com'}),
        ('foo.com', {'url': 'http://foo.com/path'}),
    ):
      self.assert_equals(expected, self.from_as1({
        'objectType': 'person',
        **fields,
      }, out_type='app.bsky.actor.defs#profileView')['handle'])

  def test_from_as1_actor_id_not_url(self):
    """Tests error handling when attempting to generate did:web."""
    self.assertEqual('did:web:foo.com', self.from_as1({
      'objectType': 'person',
      'id': 'tag:foo.com,2001:bar',
    }, out_type='app.bsky.actor.defs#profileView')['did'])

  def test_from_as1_actor_description_html(self):
    summary = '<p>Some <br> <em>HTML</em></p>  ok?'
    self.assertEqual({
      '$type': 'app.bsky.actor.profile',
      'description': 'Some\n_HTML_\n\nok?',
      'fooOriginalDescription': summary,
    }, self.from_as1({
      'objectType': 'person',
      'summary': summary,
    }))

  def test_from_as1_actor_description_plain_text(self):
    self.assertEqual({
      '$type': 'app.bsky.actor.profile',
      'description': 'Some\n  plain  text\n\nok?',
      'fooOriginalDescription': 'Some\n  plain  text\n\nok?',
    }, self.from_as1({
      'objectType': 'person',
      'summary': 'Some\n  plain  text\n\nok?',
    }))

  def test_from_as1_actor_inline_string_image(self):
    summary = '<p>Some <br> <em>HTML</em></p>  ok?'
    self.assertEqual({
      '$type': 'app.bsky.actor.profile',
      'avatar': BLOB,
    }, self.from_as1({
      'objectType': 'person',
      'image': 'http://foo/pic',
    }, blobs={'http://foo/pic': BLOB}))

  def test_from_as1_actor_composite_url(self):
    self.assertEqual({
      '$type': 'app.bsky.actor.defs#profileView',
      'did': 'did:web:rodentdisco.co.uk',
      'handle': 'rodentdisco.co.uk',
      'website': 'https://rodentdisco.co.uk/author/dan/',
      'fooOriginalUrl': 'https://rodentdisco.co.uk/author/dan/',
    }, self.from_as1({
      'objectType': 'person',
      'url': {
        "displayName": "my web site",
        "value": "https://rodentdisco.co.uk/author/dan/"
      },
    }, out_type='app.bsky.actor.defs#profileView'))

  def test_from_as1_actor_pinned_post_no_client(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'pinnedPost': {
        'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
      },
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'type': 'OrderedCollection',
        'orderedItems': [
          'at://did:fo:o/app.bsky.feed.post/bar',
          'at://did:fo:o/app.bsky.feed.post/baz',
        ],
      },
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
    'cid': 'sydddddd',
    'value': {'x': 'y'},
  }))
  def test_from_as1_actor_pinned_post(self, mock_get):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'pinnedPost': {
        'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
        'cid': 'sydddddd',
      },
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'type': 'OrderedCollection',
        'orderedItems': [
          'at://did:fo:o/app.bsky.feed.post/bar',
          'at://did:fo:o/app.bsky.feed.post/baz',
        ],
      },
    }, client=self.bs))
    self.assert_call(mock_get, 'com.atproto.repo.getRecord'
                     '?repo=did%3Afo%3Ao&collection=app.bsky.feed.post&rkey=bar')

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
    'cid': 'sydddddd',
    'value': {'x': 'y'},
  }))
  def test_from_as1_actor_pinned_post_object(self, mock_get):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'pinnedPost': {
        'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
        'cid': 'sydddddd',
      },
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'type': 'OrderedCollection',
        'orderedItems': [
          {'id': 'at://did:fo:o/app.bsky.feed.post/bar'},
          'at://did:fo:o/app.bsky.feed.post/baz',
        ],
      },
    }, client=self.bs))
    self.assert_call(mock_get, 'com.atproto.repo.getRecord'
                     '?repo=did%3Afo%3Ao&collection=app.bsky.feed.post&rkey=bar')

  @patch.object(util.session, 'get', return_value=requests_response(status=404))
  def test_from_as1_actor_pinned_post_fetch_fails(self, mock_get):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'type': 'Collection',
        'items': ['at://did:fo:o/app.bsky.feed.post/bar'],
      },
    }, client=self.bs))
    self.assert_call(mock_get, 'com.atproto.repo.getRecord'
                     '?repo=did%3Afo%3Ao&collection=app.bsky.feed.post&rkey=bar')

  def test_from_as1_actor_skip_pinned_post_not_atproto(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'type': 'Collection',
        'items': ['http://foo/bar'],
      },
    }, client=self.bs, raise_=True))

  def test_from_as1_actor_pinned_post_empty_featured_collection(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
    }, self.from_as1({
      'objectType': 'person',
      'featured': {
        'id': 'https://planet.moe/users/alice/collections/featured',
        'type': 'OrderedCollection',
        'totalItems': 0,
        'orderedItems': [],
      },
    }, client=self.bs, raise_=True))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
    'cid': 'sydddddd',
    'value': {'x': 'y'},
  }))
  def test_from_as1_actor_pinned_post_not_in_spark_profile(self, _):
    actor = {
      'objectType': 'person',
      'featured': {'items': ['at://did:fo:o/app.bsky.feed.post/bar']},
    }
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'pinnedPost': {
        'uri': 'at://did:fo:o/app.bsky.feed.post/bar',
        'cid': 'sydddddd',
      },
    }, {
      '$type': 'so.sprk.actor.profile',
    }, {
      '$type': 'social.grain.actor.profile',
    }], self.from_as1(actor, client=self.bs, multiple=True))

    self.assert_equals({
      '$type': 'so.sprk.actor.profile',
    }, self.from_as1(actor, client=self.bs, out_type='so.sprk.actor.profile'))

  def test_from_as1_actor_multiple_proxy_links(self):
    meta_links = {
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://inst/alice',
          'rel': 'alternate',
          'mediaType': 'application/activity+json',
        }],
      },
    }
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'links': [{'uri': '', 'cid': ''}],
      **meta_links,
    }, {
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      **meta_links,
    }, {
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      **meta_links,
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }], self.from_as1({
      **ACTOR_AS,
      'url': ['https://alice.com/', {
        'value': 'https://inst/alice',
        'rel': 'alternate',
        'mimeType': 'application/activity+json',
      }],
    }, multiple=True))

  def test_from_as1_actor_multiple_without_monetization(self):
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'links': [{'uri': '', 'cid': ''}],
    }, {
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }], self.from_as1(ACTOR_AS, multiple=True))

  def test_from_as1_actor_to_spark_profile(self):
    self.assert_equals({
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, self.from_as1({**ACTOR_AS, 'pronouns': 'she/her'},
                     out_type='so.sprk.actor.profile',
                     blobs={'https://alice.com/alice.jpg': NEW_BLOB}))

  def test_from_as1_actor_to_grain_profile(self):
    self.assert_equals({
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, self.from_as1({
      **ACTOR_AS,
      'objectType': 'service',
      'pronouns': 'she/her',
      'image': [
        {'url': 'https://alice.com/alice.jpg'},
        {'url': 'https://alice.com/banner.jpg', 'objectType': 'featured'},
      ],
    }, out_type='social.grain.actor.profile', blobs={
      'https://alice.com/alice.jpg': NEW_BLOB,
      'https://alice.com/banner.jpg': OLD_BLOB,
    }))

  def test_from_as1_actor_multiple_blobs_bot_label(self):
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'banner': OLD_BLOB,
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': BOT_LABEL}],
      },
      'links': [{'uri': '', 'cid': ''}],
    }, {
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'banner': OLD_BLOB,
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': BOT_LABEL}],
      },
    }, {
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }], self.from_as1({
      **ACTOR_AS,
      'objectType': 'service',
      'image': [
        {'url': 'https://alice.com/alice.jpg'},
        {'url': 'https://alice.com/banner.jpg', 'objectType': 'featured'},
      ],
    }, multiple=True, blobs={
      'https://alice.com/alice.jpg': NEW_BLOB,
      'https://alice.com/banner.jpg': OLD_BLOB,
    }))

  def test_from_as1_actor_multiple_with_monetization(self):
    actor_with_wallet = {
      **ACTOR_AS,
      'monetization': '$wallet.example.com/alice',
    }
    expected = [{
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
      'links': [{'uri': '', 'cid': ''}],
    }, {
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'website': 'https://alice.com/',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'fooOriginalDescription': 'hi there',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }, {
      '$type': 'community.lexicon.payments.webMonetization',
      'address': 'https://wallet.example.com/alice',
    },]
    self.assert_equals(expected, self.from_as1(actor_with_wallet, multiple=True))

  def test_from_as1_actor_multiple_links(self):
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'website': 'https://alice.com/',
      'fooOriginalUrl': 'https://alice.com/',
      'links': [
        {'uri': '', 'cid': ''},
        {'uri': '', 'cid': ''},
      ],
    }, {
      '$type': 'so.sprk.actor.profile',
      'website': 'https://alice.com/',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'social.grain.actor.profile',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.blog/',
      'title': 'My blog',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }], self.from_as1({
      'objectType': 'person',
      'url': 'https://alice.com/',
      'urls': [
        'https://alice.com/',
        {'displayName': 'My blog', 'value': 'https://alice.blog/'},
        'acct:alice@alice.com',
      ],
    }, multiple=True))

    # assert_equals ignores None values, but lexicon validation doesn't allow them
    got = self.from_as1({'objectType': 'person', 'url': 'https://alice.com/'},
                        multiple=True)
    self.assertNotIn('title', got[3])

  def test_from_as1_actor_multiple_links_invalid(self):
    self.assert_equals([{
      '$type': 'app.bsky.actor.profile',
      'website': 'https://alice.com/',
      'fooOriginalUrl': 'https://alice.com/',
      'links': [{'uri': '', 'cid': ''}],
    }, {
      '$type': 'so.sprk.actor.profile',
      'website': 'https://alice.com/',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'social.grain.actor.profile',
      'fooOriginalUrl': 'https://alice.com/',
    }, {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.com/',
      'title': 'x' * 39 + '…',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }], self.from_as1({
      'objectType': 'person',
      'url': 'https://alice.com/',
      'urls': [
        {'displayName': 'x' * 50, 'value': 'https://alice.com/'},
        'https://exa mple.com/',
        'https://alice.com/' + 'x' * 9000,
      ],
    }, multiple=True))

  def test_from_as1_link(self):
    link = {
      'objectType': 'link',
      'value': 'https://alice.blog/',
      'displayName': 'My blog',
      'published': '2022-01-02T03:04:05.000Z',
    }
    expected = {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.blog/',
      'title': 'My blog',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }
    self.assertEqual(expected, from_as1(link))
    self.assertEqual(expected, from_as1(link, out_type='app.bsky.actor.link'))

    with self.assertRaises(ValueError):
      from_as1(link, out_type='app.bsky.feed.post')

  def test_from_as1_validate_true(self):
    link = {
      'objectType': 'link',
      'value': 'https://exa mple.com/',
    }
    self.assertEqual({
      '$type': 'app.bsky.actor.link',
      'url': 'https://exa mple.com/',
      'createdAt': '1970-01-01T00:00:00.000Z',
    }, from_as1(link, out_type='app.bsky.actor.link'))

    with self.assertRaises(ValidationError):
      from_as1(link, out_type='app.bsky.actor.link', validate=True)

  def test_from_as1_actor_links_not_multiple(self):
    self.assert_equals({
      '$type': 'app.bsky.actor.profile',
      'website': 'https://alice.com/',
      'fooOriginalUrl': 'https://alice.com/',
    }, self.from_as1({
      'objectType': 'person',
      'url': 'https://alice.com/',
      'urls': [{'displayName': 'My blog', 'value': 'https://alice.blog/'}],
    }))

  def test_from_as1_post_multiple(self):
    self.assert_equals([{
      '$type': 'app.bsky.feed.post',
      'text': 'My original post',
      'fooOriginalText': 'My original post',
      'createdAt': '2007-07-07T03:04:05.000Z',
    }], self.from_as1({
      'objectType': 'note',
      'content': 'My original post',
      'published': '2007-07-07T03:04:05',
    }, multiple=True))

  def test_from_as1_actor_to_publication(self):
    self.assert_equals({
      '$type': 'site.standard.publication',
      'url': 'https://foo.com',
      'name': 'Alice',
      'description': 'hi there',
    }, from_as1(ACTOR_AS, out_type='site.standard.publication', domain='foo.com'))

  def test_from_as1_actor_to_publication_with_icon(self):
    self.assert_equals({
      '$type': 'site.standard.publication',
      'url': 'https://foo.com',
      'name': 'Alice',
      'description': 'hi there',
      'icon': BLOB,
    }, from_as1(ACTOR_AS, out_type='site.standard.publication', domain='foo.com',
                blobs={'https://alice.com/alice.jpg': BLOB}))

  def test_from_as1_actor_to_publication_without_domain(self):
    with self.assertRaises(ValueError):
      from_as1(ACTOR_AS, out_type='site.standard.publication')

  def test_from_as1_place_geo(self):
    self.assert_equals({
      '$type': 'community.lexicon.location.geo',
      'name': 'the place',
      'latitude': '38.3004',
      'longitude': '-76.50745',
    }, from_as1({
      'objectType': 'place',
      'displayName': 'the place',
      'latitude': 38.3004,
      'longitude': -76.50745,
      'address': {
        'locality': 'Springfield',
        'country': 'US',
      },
    }))

  def test_from_as1_place_address(self):
    expected = {
      '$type': 'community.lexicon.location.address',
      'name': 'the place',
      'street': '123 Main St',
      'locality': 'Springfield',
      'region': 'OR',
      'postalCode': '97477',
      'country': 'US',
    }
    place = {
      'objectType': 'place',
      'displayName': 'the place',
      'address': {
        'streetAddress': '123 Main St',
        'locality': 'Springfield',
        'region': 'OR',
        'postalCode': '97477',
        'country': 'US',
      },
    }
    self.assert_equals(expected, from_as1(place))

    place.update({'latitude': 38.3004, 'longitude': -76.50745})
    self.assert_equals(expected, from_as1(
      place, out_type='community.lexicon.location.address'))

  def test_from_as1_place_string_address(self):
    self.assert_equals({
      '$type': 'community.lexicon.location.address',
      'name': 'the place',
      'street': '123 Main St, Springfield, OR',
      'country': '--',
    }, from_as1({
      'objectType': 'place',
      'displayName': 'the place',
      'address': '123 Main St, Springfield, OR',
    }))

  def test_from_as1_place_address_without_country(self):
    self.assert_equals({
      '$type': 'community.lexicon.location.address',
      'name': 'the place',
      'locality': 'Springfield',
      'country': '--',
    }, from_as1({
      'objectType': 'place',
      'displayName': 'the place',
      'address': {'locality': 'Springfield'},
    }))

  def test_from_as1_place_not_enough_data(self):
    for place in (
        {'displayName': 'the place'},
        {'latitude': 38.3004},
        {'address': {}},
        {'address': ''},
    ):
      with self.subTest(place=place), self.assertRaises(ValueError):
        from_as1({'objectType': 'place', **place})

    with self.assertRaises(ValueError):
      from_as1({
        'objectType': 'place',
        'address': {'country': 'US'},
      }, out_type='community.lexicon.location.geo')

  def test_from_as1_event(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'description': 'this event is gonna be great',
      'createdAt': '2017-01-22T01:29:15.000Z',
      'startsAt': '2017-07-13T00:30:00.000Z',
      'endsAt': '2017-07-13T02:30:00.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.location.geo',
        'name': 'the place',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }],
      'uris': [
        {'uri': 'http://example.com/event-xyz'},
        {'uri': 'http://example.com/tickets'},
      ],
    }, from_as1({
      'objectType': 'event',
      'id': 'tag:example.com,2011:event-xyz',
      'url': 'http://example.com/event-xyz',
      'urls': [{'value': 'http://example.com/tickets'}],
      'displayName': 'XYZ',
      'summary': "it's happening!",
      'content': '<p>this event is gonna be great</p>',
      'published': '2017-01-22T01:29:15+00:00',
      'startTime': '2017-07-12T17:30:00-07:00',
      'endTime': '2017-07-12T19:30:00-07:00',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'latitude': 38.3004,
        'longitude': -76.50745,
      },
    }))

  def test_from_as1_event_multiple_post(self):
    self.assert_equals([{
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'description': 'this event is gonna be great',
      'createdAt': '2017-01-22T01:29:15.000Z',
      'startsAt': '2017-07-13T00:30:00.000Z',
      'endsAt': '2017-07-13T02:30:00.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.location.address',
        'name': 'the place',
        'street': '123 Main St',
        'locality': 'Springfield',
        'country': 'US',
      }, {
        '$type': 'community.lexicon.location.geo',
        'name': 'the place',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }],
      'uris': [{'uri': 'http://example.com/event-xyz'}],
    }, {
      '$type': 'app.bsky.feed.post',
      'text': '[Event] XYZ\n\n📅 2017-07-12 17:30 – 19:30 UTC-07:00\n📍 the place, 123 Main St, Springfield, US',
      'createdAt': '2017-01-22T01:29:15.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://example.com/event-xyz',
          'title': 'XYZ',
          'description': 'this event is gonna be great',
          'thumb': BLOB,
        },
      },
    }], from_as1({
      'objectType': 'event',
      'url': 'http://example.com/event-xyz',
      'displayName': 'XYZ',
      'summary': "it's happening!",
      'content': '<p>this event is gonna be great</p>',
      'image': NEW_BLOB_URL,
      'published': '2017-01-22T01:29:15+00:00',
      'startTime': '2017-07-12T17:30:00-07:00',
      'endTime': '2017-07-12T19:30:00-07:00',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'latitude': 38.3004,
        'longitude': -76.50745,
        'address': {
          'streetAddress': '123 Main St',
          'locality': 'Springfield',
          'country': 'US',
        },
      },
    }, multiple=True, blobs={NEW_BLOB_URL: BLOB}))

  def test_from_as1_event_multiple_post_minimal(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '[Event] XYZ\n\n📅 2017-07-13 00:30 UTC\n📍 123 Main St, Springfield\n\nit will be great',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'content': 'it will be great',
      'startTime': '2017-07-13T00:30:00Z',
      'location': {
        'objectType': 'place',
        'address': '123 Main St, Springfield',
      },
    }, multiple=True)[1])

  def test_from_as1_event_minimal(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': '',
      'description': "it's happening!",
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'event',
      'summary': "it's happening!",
    }))

  def test_from_as1_event_address_location(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.location.address',
        'name': 'the place',
        'street': '123 Main St',
        'locality': 'Springfield',
        'region': 'OR',
        'postalCode': '97477',
        'country': 'US',
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'url': 'http://the/place',
        'address': {
          'streetAddress': '123 Main St',
          'locality': 'Springfield',
          'region': 'OR',
          'postalCode': '97477',
          'country': 'US',
        },
      },
    }))

  def test_from_as1_event_address_and_geo_locations(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.location.address',
        'name': 'the place',
        'locality': 'Springfield',
        'country': 'US',
      }, {
        '$type': 'community.lexicon.location.geo',
        'name': 'the place',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'latitude': 38.3004,
        'longitude': -76.50745,
        'address': {
          'locality': 'Springfield',
          'country': 'US',
        },
      },
    }))

  def test_from_as1_event_multiple_locations(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.location.geo',
        'name': 'the place',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }, {
        '$type': 'community.lexicon.calendar.event#uri',
        'uri': 'http://other/place',
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': [{
        'objectType': 'place',
        'displayName': 'the place',
        'latitude': 38.3004,
        'longitude': -76.50745,
      }, {
        'objectType': 'place',
        'url': 'http://other/place',
      }],
    }))

  def test_from_as1_event_url_location(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'locations': [{
        '$type': 'community.lexicon.calendar.event#uri',
        'name': 'the place',
        'uri': 'http://the/place',
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'url': 'http://the/place',
      },
    }))

  def test_from_as1_event_name_only_location(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
      },
    }))

  def test_from_as1_event_online(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#virtual',
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'isOnline': True,
    }))

  def test_from_as1_event_online_with_location(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'mode': 'community.lexicon.calendar.event#hybrid',
      'locations': [{
        '$type': 'community.lexicon.location.geo',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'isOnline': True,
      'location': {
        'objectType': 'place',
        'latitude': 38.3004,
        'longitude': -76.50745,
      },
    }))

  def test_from_as1_event_media(self):
    self.assert_equals({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'media': [{
        'role': 'thumbnail',
        'content': NEW_BLOB,
        'alt': 'a thumb',
        'aspect_ratio': {'width': 800, 'height': 600},
      }, {
        'role': 'header',
        'content': BLOB,
      }],
    }, from_as1({
      'objectType': 'event',
      'displayName': 'XYZ',
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'a thumb',
        'width': 800,
        'height': 600,
      }, {
        'objectType': 'featured',
        'url': 'http://pic/header',
      }, 'http://pic/no-blob'],
    }, blobs={NEW_BLOB_URL: NEW_BLOB, 'http://pic/header': BLOB}))

  def test_from_as1_rsvp(self):
    for verb, status in (
        ('rsvp-yes', 'going'),
        ('rsvp-no', 'notgoing'),
        ('rsvp-maybe', 'interested'),
        ('rsvp-interested', 'interested'),
    ):
      with self.subTest(verb=verb):
        self.assert_equals({
          '$type': 'community.lexicon.calendar.rsvp',
          'subject': {
            'uri': 'at://did:al:ice/community.lexicon.calendar.event/123',
            'cid': '',
          },
          'status': f'community.lexicon.calendar.rsvp#{status}',
        }, from_as1({
          'objectType': 'activity',
          'verb': verb,
          'object': 'at://did:al:ice/community.lexicon.calendar.event/123',
        }))

  # https://codeberg.org/fediverse/fep/src/branch/main/fep/9967/fep-9967.md#vote-object
  def test_from_as1_poll_vote(self):
    vote = {
      'objectType': 'vote',
      'id': 'https://inst/votes/1',
      'author': 'https://inst/bob',
      'inReplyTo': [{'id': 'at://did:al:ice/community.blacksky.assembly.conversation/123'}],
      'displayName': 'foo is best',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assert_equals({
      '$type': 'community.blacksky.assembly.vote',
      'subject': {'uri': '', 'cid': ''},
      'value': -1,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1(vote))

    # not on a Blacksky conversation
    with self.assertRaises(ValueError):
      from_as1({**vote, 'inReplyTo': 'https://inst/poll'})

  def test_from_as1_question(self):
    question = {
      'objectType': 'question',
      'id': 'https://inst/poll',
      'content': '<p>which is best?</p>',
      'published': '2022-01-02T03:04:05+00:00',
      'endTime': '2022-05-04T21:22:04Z',
      'options': [{
        'objectType': 'note',
        'displayName': 'foo',
        'replies': {'objectType': 'collection', 'totalItems': 3},
      }, {
        'objectType': 'note',
        'displayName': 'bar',
      }],
    }
    conversation = {
      '$type': 'community.blacksky.assembly.conversation',
      'topic': 'which is best?',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }
    self.assert_equals(conversation, from_as1(question))

    self.assert_equals([conversation, {
      '$type': 'community.blacksky.assembly.statement',
      'conversation': {'uri': '', 'cid': ''},
      'text': 'foo',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, {
      '$type': 'community.blacksky.assembly.statement',
      'conversation': {'uri': '', 'cid': ''},
      'text': 'bar',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }], from_as1(question, multiple=True))

  def test_from_as1_article_multiple(self):
    self.assert_equals([{
      '$type': 'app.bsky.feed.post',
      'text': 'This is the summary',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': 'My big article',
          'description': 'some long long long text',
        },
      },
    }, {
      '$type': 'site.standard.document',
      'site': 'http://my',
      'path': '/article',
      'title': 'My big article',
      'description': 'This is the summary',
      'textContent': 'some long long long text',
      'publishedAt': '2022-01-02T03:04:05.000Z',
    }], from_as1({
      'objectType': 'article',
      'url': 'http://my/article',
      'displayName': 'My big article',
      'summary': 'This is the summary',
      'content': 'some long long long text',
    }, multiple=True))

  def test_from_as1_article_multiple_with_tags_and_updated(self):
    self.assert_equals([{
      '$type': 'app.bsky.feed.post',
      'text': 'Article **summary**',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://example.com/post',
          'title': 'Test Article',
          'description': 'Full _article_ content here',
        },
      },
    }, {
      '$type': 'site.standard.document',
      'site': 'http://example.com',
      'path': '/post',
      'title': 'Test Article',
      'description': 'Article **summary**',
      'textContent': 'Full _article_ content here',
      'tags': ['programming', 'testing'],
      'publishedAt': '2022-01-02T03:04:05.000Z',
      'updatedAt': '2022-01-03T04:05:06.000Z',
    }], from_as1({
      'objectType': 'article',
      'url': 'http://example.com/post',
      'displayName': 'Test Article',
      'summary': 'Article <b>summary</b>',
      'content': 'Full <em>article</em> content here',
      'published': '2022-01-02T03:04:05',
      'updated': '2022-01-03T04:05:06',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'programming',
      }, {
        'objectType': 'hashtag',
        'displayName': 'testing',
      }],
    }, multiple=True))

  def test_from_as1_article_to_document_dedupes_tags(self):
    self.assert_equals({
      '$type': 'site.standard.document',
      'site': 'http://example.com',
      'path': '/post',
      'title': 'Test Article',
      'tags': ['python', 'web'],
      'publishedAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'article',
      'url': 'http://example.com/post',
      'displayName': 'Test Article',
      'published': '2022-01-02T03:04:05',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'python',
      }, {
        'objectType': 'hashtag',
        'displayName': 'web',
      }, {
        'objectType': 'hashtag',
        'displayName': 'python',
      }, {
        'objectType': 'hashtag',
        'displayName': 'web',
      }],
    }, out_type='site.standard.document'))

  def test_from_as1_article_to_document_truncates_long_tags(self):
    self.assert_equals({
      '$type': 'site.standard.document',
      'site': 'http://example.com',
      'path': '/post',
      'title': 'Test Article',
      'tags': ['x' * 127 + '…', 'short'],
      'publishedAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'article',
      'url': 'http://example.com/post',
      'displayName': 'Test Article',
      'published': '2022-01-02T03:04:05',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'x' * 200,
      }, {
        'objectType': 'hashtag',
        'displayName': 'short',
      }],
    }, out_type='site.standard.document'))

  def test_from_as1_embed(self):
    self.assert_equals(POST_BSKY_EMBED, self.from_as1(POST_AS_EMBED))

  def test_from_as1_embed_out_type_postView(self):
    got = self.from_as1(POST_AS_EMBED, out_type='app.bsky.feed.defs#postView')
    self.assert_equals(POST_VIEW_BSKY_EMBED, got)

  def test_from_as1_facet_link_and_embed(self):
    self.assert_equals({
      **POST_BSKY_EMBED,
      'facets': [FACET_LINK],
    }, self.from_as1({
      **POST_AS_EMBED,
      'tags': [TAG_LINK],
    }))

  def test_from_as1_facet_link_with_title(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'foo baz',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'facets': [{
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://li/nk',
        }],
        '$type': 'app.bsky.richtext.facet',
        'index': {
          'byteStart': 4,
          'byteEnd': 7,
        },
      }],
    }, from_as1({
      'objectType': 'note',
      'content': 'foo <a href="http://li/nk" title="bar">baz</a>',
    }))

  def test_from_as1_post_langs(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'My original post',
      'langs': ['en'],
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'note',
      'content': 'My original post',
      'contentMap': {
        'en': 'My original post',
        'fr': "Mon message d'origine",
      },
    }))

  def test_from_as1_post_bad_lang(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'My original post',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'note',
      'content': 'My original post',
      'contentMap': {
        'unknown': 'My original post',
      },
    }))

  def test_from_as1_post_langs_none_match_content(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'My original post',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'note',
      'content': 'My original post',
      'contentMap': {
        'es': 'Mi mensaje original',
        'fr': "Mon message d'origine",
      },
    }))

  def test_from_as1_article_to_embed(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': 'My big article',
          'description': 'some long long long text',
        },
      },
    }, from_as1({
      'objectType': 'article',
      'url': 'http://my/article',
      'displayName': 'My big article',
      'content': 'some long long long text',
      'image': 'http://my/pic',
    }))

  def test_from_as1_article_to_embed_with_image_blobs(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': 'My big article',
          'description': 'some long long long text',
          'thumb': BLOB,
        },
      },
    }, from_as1({
      'objectType': 'article',
      'url': 'http://my/article',
      'displayName': 'My big article',
      'content': 'some long long long text',
      'image': NEW_BLOB_URL,
    }, blobs={NEW_BLOB_URL: BLOB}))

  def test_from_as1_article_with_summary(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'This is the summary',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': 'My big article',
          'description': 'some long long long text',
        },
      },
    }, from_as1({
      'objectType': 'article',
      'url': 'http://my/article',
      'displayName': 'My big article',
      'summary': 'This is the summary',
      'content': 'some long long long text',
    }))

  def test_from_as1_article_with_summary_no_url(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'This is the summary',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'article',
      'displayName': 'My big article',
      'summary': 'This is the summary',
      'content': 'some long long long text',
    }))

  def test_from_as1_article_with_preview_html_content(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': "it's\n_html_",
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': '',
          'description': 'kawn\n_tent_',
        },
      },
    }, from_as1({
      'objectType': 'article',
      'id': 'http://my/article',
      'content': '<p>kawn <br> <em>tent</em></p>',
      'preview': {
        'objectType': 'note',
        'content': "<p>it's <br> <em>html</em></p>",
      },
    }))

  def test_from_as1_attachment_without_url_isnt_embed(self):
    self.assertEqual({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'article',
      'displayName': 'An article',
      'content': 'foo bar',
      'attachments': [{
        'objectType': 'note',
        'content': 'a citation? or footnote? ...'
      }],
    }))

  def test_from_as1_attachment_to_external_embed_thumb_blob(self):
    self.assertEqual({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/link',
          'title': 'A link',
          'description': 'foo bar',
          'thumb': BLOB,
        },
      },
    }, from_as1({
      'objectType': 'note',
      'attachments': [{
        'objectType': 'link',
        'url': 'http://my/link',
        'displayName': 'A link',
        'summary': 'foo bar',
        'image': 'http://pic',
      }],
    }, blobs={'http://pic': BLOB}))

  def test_to_external_embed(self):
    self.assertEqual({
      '$type': 'app.bsky.embed.external',
      'external': {
        '$type': 'app.bsky.embed.external#external',
        'uri': 'http://my/link',
        'title': 'A link',
        'description': 'foo bar',
        'thumb': BLOB,
      },
    }, to_external_embed({
      'objectType': 'link',
      'url': 'http://my/link',
      'displayName': 'A link',
      'summary': 'foo bar',
      'image': 'http://pic',
    }, blobs={'http://pic': BLOB}))

  def test_to_external_embed_no_title_description_blob(self):
    self.assertEqual({
      '$type': 'app.bsky.embed.external',
      'external': {
        '$type': 'app.bsky.embed.external#external',
        'uri': 'http://my/link',
        'title': '',
        'description': '',
      },
    }, to_external_embed({
      'objectType': 'link',
      'url': 'http://my/link',
      'image': 'http://pic',
    }))

  def test_to_external_embed_html_content(self):
    self.assertEqual({
      '$type': 'app.bsky.embed.external',
      'external': {
        '$type': 'app.bsky.embed.external#external',
        'uri': 'http://my/link',
        'title': 'A link',
        'description': 'some HTML stuff',
      },
    }, to_external_embed({
      'objectType': 'article',
      'url': 'http://my/link',
      'displayName': 'A link',
      'content': '<p>some <span>HTML</span> stuff</p>',
    }))

  def test_to_external_composite_url(self):
    self.assertEqual({
      '$type': 'app.bsky.embed.external',
      'external': {
        '$type': 'app.bsky.embed.external#external',
        'uri': 'http://my/post',
        'title': '',
        'description': '',
      },
    }, to_external_embed({
      'url': {
        'displayName': 'My post',
        'value': 'http://my/post',
      },
    }))

  def test_from_as1_note_display_name_as_embed(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': 'My big article',
          'description': '',
        },
      },
    }, from_as1({
      'objectType': 'note',
      'url': 'http://my/article',
      'displayName': 'My big article',
    }, as_embed=True))

  def test_from_as1_note_as_embed_no_display_name_blank_title(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'uri': 'http://my/article',
          'title': '',
          'description': 'My big article',
        },
      },
    }, from_as1({
      'objectType': 'note',
      'url': 'http://my/article',
      'content': 'My big article',
    }, as_embed=True))

  def test_from_as1_repost(self):
    self.assert_equals(REPOST_BSKY_NO_CIDS, self.from_as1(REPOST_AS))

  @patch.object(util.session, 'get')
  def test_from_as1_like_and_repost_non_bluesky_validate_false(self, mock_get):
    for verb, type in ('like', 'app.bsky.feed.like'), ('share', 'app.bsky.feed.repost'):
      with self.subTest(verb=verb):
        self.assert_equals({
          '$type': type,
          'subject': {'uri': 'https://mas.to/post'},
          'createdAt': '2022-01-02T03:04:05.000Z',
        }, self.from_as1({
          'objectType': 'activity',
          'verb': verb,
          'object': 'https://mas.to/post',
        }, client=self.bs.client, raise_=True, validate=False))

    mock_get.assert_not_called()

  def test_from_as1_like_and_repost_of_spark_post(self):
    for verb, type in (
        ('like', 'so.sprk.feed.like'),
        ('share', 'so.sprk.feed.repost'),
    ):
      for object in ('at://did:al:ice/so.sprk.feed.post/tid',
                     'https://sprk.so/post/did:al:ice/tid'):
        with self.subTest(verb=verb, object=object):
          self.assert_equals({
            '$type': type,
            'subject': {
              'uri': 'at://did:al:ice/so.sprk.feed.post/tid',
              'cid': '',
            },
            'createdAt': '2022-01-02T03:04:05.000Z',
          }, self.from_as1({
            'objectType': 'activity',
            'verb': verb,
            'object': object,
          }))

  def test_from_as1_like_of_grain_gallery(self):
    expected = {
      '$type': 'social.grain.favorite',
      'subject': 'at://did:al:ice/social.grain.gallery/tid',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }
    like = {
      'objectType': 'activity',
      'verb': 'like',
      'object': 'at://did:al:ice/social.grain.gallery/tid',
    }
    self.assert_equals(expected, self.from_as1(like))
    self.assert_equals(expected, self.from_as1(like, out_type='social.grain.favorite'))

  def test_from_as1_like_and_repost_out_type_overrides_inferred(self):
    for verb, bsky, spark in (
        ('like', 'app.bsky.feed.like', 'so.sprk.feed.like'),
        ('share', 'app.bsky.feed.repost', 'so.sprk.feed.repost'),
    ):
      with self.subTest(verb=verb):
        got = self.from_as1({
          'objectType': 'activity',
          'verb': verb,
          'object': 'at://did:al:ice/so.sprk.feed.post/tid',
        }, out_type=bsky)
        self.assertEqual(bsky, got['$type'])

        got = self.from_as1({
          'objectType': 'activity',
          'verb': verb,
          'object': 'at://did:al:ice/app.bsky.feed.post/tid',
        }, out_type=spark)
        self.assertEqual(spark, got['$type'])

  def test_from_as1_repost_reasonRepost(self):
    got = self.from_as1(REPOST_AS, out_type='app.bsky.feed.defs#reasonRepost')
    self.assert_equals(REPOST_BSKY_REASON, got)

  def test_from_as1_repost_feedViewPost(self):
    got = self.from_as1(REPOST_AS, out_type='app.bsky.feed.defs#feedViewPost')
    self.assert_equals(REPOST_BSKY_FEED_VIEW_POST, got)

  def test_from_as1_repost_convert_bsky_app_url(self):
    repost_as = copy.deepcopy(REPOST_AS)
    del repost_as['object']['id']

    repost_bsky = copy.deepcopy(REPOST_BSKY_NO_CIDS)
    repost_bsky['subject']['uri'] = 'at://alice.com/app.bsky.feed.post/tid'
    self.assert_equals(repost_bsky, self.from_as1(repost_as))

  @patch.object(util.session, 'get')
  def test_from_as1_repost_client(self, mock_get):
    mock_get.return_value = requests_response({
      'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
      'cid': 'sydddddd',
      'value': {},
    })

    expected = copy.deepcopy(REPOST_BSKY)
    expected['subject']['cid'] = 'sydddddd'
    self.assert_equals(expected, self.from_as1(REPOST_AS, client=self.bs.client))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=tid')

  @patch.object(util.session, 'get', side_effect=requests.ConnectionError())
  def test_from_as1_repost_raise_object_not_found(self, mock_get):
    with self.assertRaises(ValueError):
      self.from_as1(REPOST_AS, client=self.bs.client, raise_=True)

  def test_from_as1_reply(self):
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(REPLY_AS))
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(REPLY_AS['object']))

  def test_from_as1_reply_to_website(self):
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(REPLY_TO_WEBSITE_AS))
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(REPLY_TO_WEBSITE_AS['object']))
    reply_to_website_at_uri = copy.deepcopy(REPLY_TO_WEBSITE_AS)
    reply_to_website_at_uri['object']['inReplyTo'][2]['url'] = \
      'at://did:al:ice/app.bsky.feed.post/parent-tid'
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(reply_to_website_at_uri))

  def test_from_as1_reply_postView(self):
    expected = copy.deepcopy(REPLY_POST_VIEW_BSKY)
    expected.update({
      'cid': '',
      'record': REPLY_BSKY_NO_CIDS,
    })

    for input in REPLY_AS, REPLY_AS['object']:
      got = self.from_as1(input, out_type='app.bsky.feed.defs#postView')
      self.assert_equals(expected, got, ignore=['author'])

  def test_from_as1_reply_convert_bsky_app_url(self):
    reply_as = copy.deepcopy(REPLY_AS)
    reply_as['object']['inReplyTo'] = \
      'https://bsky.app/profile/did:al:ice/post/parent-tid'
    self.assert_equals(REPLY_BSKY_NO_CIDS, self.from_as1(reply_as))

  @patch.object(util.session, 'get')
  def test_from_as1_reply_client(self, mock_get):
    mock_get.return_value = requests_response({
      'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
      'cid': 'sydddddd',
      'value': {},
    })

    expected = copy.deepcopy(REPLY_BSKY)
    expected['reply']['root']['cid'] = expected['reply']['parent']['cid'] = 'sydddddd'
    self.assert_equals(expected, self.from_as1(REPLY_AS['object'],
                                               client=self.bs.client))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=parent-tid')

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
    'cid': 'my+parent+syd',
    'value': {
      **POST_BSKY,
      'reply': {
        '$type': 'app.bsky.feed.post#replyRef',
        'parent': {
          'uri': 'at://did:bo:b/app.bsky.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
        'root': {
          'uri': 'at://did:bo:b/app.bsky.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
      },
    },
  }))
  def test_from_as1_reply_client_root(self, mock_get):
    self.assert_equals({
      **REPLY_BSKY,
      'reply': {
        '$type': 'app.bsky.feed.post#replyRef',
        'parent': {
          'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
          'cid': 'my+parent+syd',
        },
        'root': {
          'uri': 'at://did:bo:b/app.bsky.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
      },
    }, self.from_as1(REPLY_AS['object'], client=self.bs.client))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=parent-tid')

  def test_from_as1_reply_to_spark_post(self):
    expected = {
      '$type': 'so.sprk.feed.reply',
      'text': 'I hereby reply to this',
      'fooOriginalText': 'I hereby reply to this',
      'fooOriginalUrl': 'https://bsky.app/profile/did:dy:d/post/tid',
      'createdAt': '2008-08-08T03:04:05.000Z',
      'reply': {
        '$type': 'so.sprk.feed.reply#replyRef',
        'root': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': '',
        },
        'parent': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': '',
        },
      },
    }

    for in_reply_to in ('at://did:al:ice/so.sprk.feed.post/parent-tid',
                        'https://sprk.so/post/did:al:ice/parent-tid'):
      with self.subTest(in_reply_to=in_reply_to):
        reply = {**REPLY_AS['object'], 'inReplyTo': in_reply_to}
        self.assert_equals(expected, self.from_as1(reply))
        self.assert_equals([expected], self.from_as1(reply, multiple=True))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/so.sprk.feed.reply/parent-tid',
    'cid': 'my+parent+syd',
    'value': {
      '$type': 'so.sprk.feed.reply',
      'text': 'foo',
      'createdAt': '2007-07-07T03:04:05.000Z',
      'reply': {
        'parent': {
          'uri': 'at://did:bo:b/so.sprk.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
        'root': {
          'uri': 'at://did:bo:b/so.sprk.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
      },
    },
  }))
  def test_from_as1_reply_to_spark_reply_client_root(self, mock_get):
    self.assert_equals({
      '$type': 'so.sprk.feed.reply',
      'text': 'I hereby reply to this',
      'fooOriginalText': 'I hereby reply to this',
      'fooOriginalUrl': 'https://bsky.app/profile/did:dy:d/post/tid',
      'createdAt': '2008-08-08T03:04:05.000Z',
      'reply': {
        '$type': 'so.sprk.feed.reply#replyRef',
        'parent': {
          'uri': 'at://did:al:ice/so.sprk.feed.reply/parent-tid',
          'cid': 'my+parent+syd',
        },
        'root': {
          'uri': 'at://did:bo:b/so.sprk.feed.post/root-tid',
          'cid': 'my+root+syd',
        },
      },
    }, self.from_as1({
      **REPLY_AS['object'],
      'inReplyTo': 'at://did:al:ice/so.sprk.feed.reply/parent-tid',
    }, client=self.bs.client))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=so.sprk.feed.reply&rkey=parent-tid')

  def test_from_as1_reply_to_grain_gallery(self):
    expected = {
      '$type': 'social.grain.comment',
      'text': 'I hereby reply to this',
      'subject': 'at://did:al:ice/social.grain.gallery/gallery-tid',
      'fooOriginalText': 'I hereby reply to this',
      'fooOriginalUrl': 'https://bsky.app/profile/did:dy:d/post/tid',
      'createdAt': '2008-08-08T03:04:05.000Z',
    }
    reply = {
      **REPLY_AS['object'],
      'inReplyTo': 'at://did:al:ice/social.grain.gallery/gallery-tid',
    }
    self.assert_equals(expected, self.from_as1(reply))
    self.assert_equals([expected], self.from_as1(reply, multiple=True))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:bo:b/social.grain.comment/parent-tid',
    'cid': 'my+parent+syd',
    'value': {
      '$type': 'social.grain.comment',
      'text': 'foo',
      'subject': 'at://did:al:ice/social.grain.gallery/gallery-tid',
      'createdAt': '2007-07-07T03:04:05.000Z',
    },
  }))
  def test_from_as1_reply_to_grain_comment(self, mock_get):
    self.assert_equals({
      '$type': 'social.grain.comment',
      'text': 'I hereby reply to this',
      'subject': 'at://did:al:ice/social.grain.gallery/gallery-tid',
      'replyTo': 'at://did:bo:b/social.grain.comment/parent-tid',
      'fooOriginalText': 'I hereby reply to this',
      'fooOriginalUrl': 'https://bsky.app/profile/did:dy:d/post/tid',
      'createdAt': '2008-08-08T03:04:05.000Z',
    }, self.from_as1({
      **REPLY_AS['object'],
      'inReplyTo': 'at://did:bo:b/social.grain.comment/parent-tid',
    }, client=self.bs.client))

  def test_from_as1_reply_to_grain_comment_no_client(self):
    with self.assertRaises(ValueError):
      self.from_as1({
        **REPLY_AS['object'],
        'inReplyTo': 'at://did:bo:b/social.grain.comment/parent-tid',
      })

  def test_from_as1_reply_to_grain_gallery_drops_unsupported(self):
    self.assert_equals({
      '$type': 'social.grain.comment',
      'text': 'foo #bar',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'bar',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
      'subject': 'at://did:al:ice/social.grain.gallery/gallery-tid',
      'fooOriginalText': 'foo #bar',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'comment',
      'content': 'foo #bar',
      'contentMap': {'en': 'foo #bar'},
      'inReplyTo': 'at://did:al:ice/social.grain.gallery/gallery-tid',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': '#bar',
        'startIndex': 4,
        'length': 4,
      }, {
        'objectType': 'hashtag',
        'displayName': '#baz',
      }],
      'image': [{'url': NEW_BLOB_URL, 'displayName': 'first'}],
      'sensitive': True,
      'published': '2022-01-02T03:04:05.000Z',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}))

  def test_from_as1_to_grain_comment_not_reply_to_grain(self):
    for obj in POST_AS, REPLY_AS:
      with self.subTest(obj=obj), self.assertRaises(ValueError):
        self.from_as1(obj, out_type='social.grain.comment')

  def test_from_as1_reply_to_spark_post_drops_unsupported(self):
    self.assert_equals({
      '$type': 'so.sprk.feed.reply',
      'text': 'foo #bar',
      'facets': [{
        '$type': 'so.sprk.richtext.facet',
        'features': [{
          '$type': 'so.sprk.richtext.facet#tag',
          'tag': 'bar',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
      'media': {
        '$type': 'so.sprk.media.image',
        'image': NEW_BLOB,
        'alt': 'first',
      },
      'fooOriginalText': 'foo #bar',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'reply': {
        '$type': 'so.sprk.feed.reply#replyRef',
        'root': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': '',
        },
        'parent': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': '',
        },
      },
    }, self.from_as1({
      'objectType': 'comment',
      'content': 'foo #bar',
      'inReplyTo': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': '#bar',
        'startIndex': 4,
        'length': 4,
      }, {
        'objectType': 'hashtag',
        'displayName': '#baz',
      }],
      'image': [
        {'url': 'http://pic/1', 'displayName': 'first'},
        {'url': 'http://pic/2', 'displayName': 'second'},
      ],
      'attachments': [{
        'objectType': 'link',
        'url': 'http://a/link',
      }],
    }, blobs={'http://pic/1': NEW_BLOB, 'http://pic/2': NEW_BLOB}))

  def test_from_as1_reply_out_type_overrides_inferred(self):
    spark_parent = {
      **REPLY_AS['object'],
      'inReplyTo': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
    }
    got = self.from_as1(spark_parent, out_type='app.bsky.feed.post')
    self.assertEqual('app.bsky.feed.post', got['$type'])
    self.assertEqual('at://did:al:ice/so.sprk.feed.post/parent-tid',
                     got['reply']['parent']['uri'])

    got = self.from_as1(REPLY_AS['object'], out_type='so.sprk.feed.reply')
    self.assertEqual('so.sprk.feed.reply', got['$type'])
    self.assertEqual('at://did:al:ice/app.bsky.feed.post/parent-tid',
                     got['reply']['parent']['uri'])

    with self.assertRaises(ValueError):
      self.from_as1(POST_AS, out_type='so.sprk.feed.reply')

  def test_from_as1_reply_not_bluesky_atproto(self):
    with self.assertRaises(ValueError):
      self.from_as1({
        'objectType': 'comment',
        'id': 'https://social.atiusamy.com/notes/9vdetlseu2g408ox',
        'inReplyTo': ['https://social.atiusamy.com/notes/9vder4g1u2g408ov'],
      })

  @patch.object(util.session, 'get')
  def test_from_as1_reply_not_bluesky_atproto_validate_false(self, mock_get):
    ref = {'uri': 'https://social.atiusamy.com/notes/9vder4g1u2g408ov'}
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'fooOriginalUrl': 'https://social.atiusamy.com/notes/9vdetlseu2g408ox',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'reply': {
        '$type': 'app.bsky.feed.post#replyRef',
        'root': ref,
        'parent': ref,
      },
    }, self.from_as1({
      'objectType': 'comment',
      'id': 'https://social.atiusamy.com/notes/9vdetlseu2g408ox',
      'inReplyTo': ['https://social.atiusamy.com/notes/9vder4g1u2g408ov'],
    }, validate=False, client=self.bs.client, raise_=True))

    mock_get.assert_not_called()

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_reply_client_validate_false(self, mock_get):
    expected = copy.deepcopy(REPLY_BSKY)
    expected['reply']['root']['cid'] = expected['reply']['parent']['cid'] = 'sydddddd'
    self.assert_equals(expected, self.from_as1(
      REPLY_AS['object'], client=self.bs.client, raise_=True, validate=False))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=parent-tid')

  @patch.object(util.session, 'get', return_value=requests_response(status=404))
  def test_from_as1_reply_client_fetch_fails_raise_validate_false(self, _):
    with self.assertRaises(ValueError):
      self.from_as1(REPLY_AS['object'], client=self.bs.client, raise_=True,
                    validate=False)

  def test_from_as1_reply_to_website_validate_false(self):
    self.assert_equals(REPLY_BSKY_NO_CIDS,
                       self.from_as1(REPLY_TO_WEBSITE_AS, validate=False))

  def test_base_object_bluesky_only_false(self):
    self.assertEqual({'id': 'https://foo/bar'}, self.bs.base_object(
      {'inReplyTo': 'https://foo/bar'}, bluesky_only=False))

    self.assertEqual({
      'url': 'https://bsky.app/profile/did:al:ice/post/parent-tid',
      'id': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
    }, self.bs.base_object(REPLY_TO_WEBSITE_AS['object'], bluesky_only=False))

  def test_from_as1_reply_composite_inReplyTo(self):
    reply = copy.deepcopy(REPLY_AS['object'])
    reply['inReplyTo'] = {  # this is farcaster.to_as1's inReplyTo shape
      'id': 'at://did:al:ice/app.bsky.feed.post/parent-tid',
      'author': 'farcaster://456',
    }
    self.assertEqual({
      **reply['inReplyTo'],
      'url': 'https://bsky.app/profile/did:al:ice/post/parent-tid',
    }, self.bs.base_object(reply))

  @patch.object(util.session, 'get')
  def test_from_as1_like_client(self, mock_get):
    mock_get.return_value = requests_response({
      'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
      'cid': 'sydddddd',
      'value': {},
    })

    self.assert_equals(LIKE_BSKY, self.from_as1(LIKE_AS, client=self.bs.client))

    self.assert_call(mock_get,
                     'com.atproto.repo.getRecord'
                     '?repo=did%3Aal%3Aice&collection=app.bsky.feed.post&rkey=tid')

  def test_from_as1_follow(self):
    self.assertEqual(FOLLOW_BSKY, self.from_as1(FOLLOW_AS))

  def test_from_as1_follow_no_object(self):
    with self.assertRaises(ValueError):
      self.from_as1({
        'objectType': 'activity',
        'verb': 'follow',
        'actor': 'at://did:plc:foo/com.atproto.actor.profile/123',
      })

  def test_from_as1_image_string_id(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'image': ['http://foo'],
    }))

  def test_from_as1_rewrite_published_to_createdAt(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T02:01:09.650Z',
    }, self.from_as1({
      'objectType': 'note',
      'published': '  2022-01-02 00:01:09.65-02:00 ',
    }))

  def test_from_as1_rewrite_published_no_timezone(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'createdAt': '2022-01-02T00:01:09.000Z',
    }, self.from_as1({
      'objectType': 'note',
      'published': '2022-01-02 00:01:09 ',
    }))

  def test_from_as1_bad_published(self):
    for published in 'foo bar', ' ', '\n', '\x1f':
      self.assert_equals({
        '$type': 'app.bsky.feed.post',
        'text': '',
        'createdAt': '2022-01-02T03:04:05.000Z',
      }, self.from_as1({
        'objectType': 'note',
        'published': published,
      }), msg=published)

  def test_from_as1_block(self):
    self.assert_equals({
      '$type': 'app.bsky.graph.block',
      'subject': 'https://bsky.app/profile/did:ev:e',
      'createdAt': '2022-01-02T03:04:05.000Z'
    }, self.from_as1({
      'objectType': 'activity',
      'verb': 'block',
      'actor': 'http://alice',
      'object': 'https://bsky.app/profile/did:ev:e',
    }))

  def test_from_as1_spark_follow_and_block(self):
    for verb in 'follow', 'block':
      with self.subTest(verb=verb):
        self.assert_equals({
          '$type': f'so.sprk.graph.{verb}',
          'subject': 'did:bo:b',
          'createdAt': '2022-01-02T03:04:05.000Z',
        }, self.from_as1({
          'objectType': 'activity',
          'verb': verb,
          'actor': 'did:al:ice',
          'object': 'did:bo:b',
        }, out_type=f'so.sprk.graph.{verb}', validate=True))

  def test_from_as1_follow_and_block_multiple(self):
    for verb in 'follow', 'block':
      with self.subTest(verb=verb):
        self.assert_equals([{
          '$type': f'app.bsky.graph.{verb}',
          'subject': 'did:bo:b',
          'createdAt': '2022-01-02T03:04:05.000Z',
        }, {
          '$type': f'so.sprk.graph.{verb}',
          'subject': 'did:bo:b',
          'createdAt': '2022-01-02T03:04:05.000Z',
        }], self.from_as1({
          'objectType': 'activity',
          'verb': verb,
          'actor': 'did:al:ice',
          'object': 'did:bo:b',
        }, multiple=True))

  def test_from_as1_listblock_multiple(self):
    self.assert_equals([{
      '$type': 'app.bsky.graph.listblock',
      'subject': 'at://did:us:er/app.bsky.graph.list/123',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }], self.from_as1({
      'objectType': 'activity',
      'verb': 'block',
      'actor': 'http://alice',
      'object': 'at://did:us:er/app.bsky.graph.list/123',
    }, multiple=True))

  def test_from_as1_listblock(self):
    self.assert_equals({
      '$type': 'app.bsky.graph.listblock',
      'subject': 'at://did:us:er/app.bsky.graph.list/123',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType': 'activity',
      'verb': 'block',
      'actor': 'http://alice',
      'object': 'at://did:us:er/app.bsky.graph.list/123',
    }))

  # https://docs.joinmastodon.org/spec/activitypub/#Flag
  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_flag(self, _):
    for objs in (
        ['https://bsky.app/profile/did:al:ice/post/tid',
         'http://other/post'],
        ['http://other/post',
         'https://bsky.app/profile/did:al:ice/post/tid'],
        # Mastodon sends Flags with both author and post when you report a post,
        # or report an author starting from one of their posts. prefer post if
        # available.
        ['did:al:ice',
         'at://did:al:ice/app.bsky.feed.post/tid'],
    ):
      with self.subTest(objs=objs):
        self.assert_equals({
          '$type': 'com.atproto.moderation.createReport#input',
          'reasonType': 'com.atproto.moderation.defs#reasonOther',
          'reason': 'Please take a look at this user and their posts',
          'subject': {
            '$type': 'com.atproto.repo.strongRef',
            'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
            'cid': 'sydddddd',
          },
        }, self.from_as1({
          'objectType': 'activity',
          'verb': 'flag',
          'id': 'http://flag',
          'actor': 'http://alice',
          'object': objs,
          'content': 'Please take a look at this user and their posts',
          # note that this is the user being reported
          'to': 'did:bo:b',
        }, client=self.bs.client))

    # DID (repo) object
    self.assert_equals({
      '$type': 'com.atproto.moderation.createReport#input',
      'reasonType': 'com.atproto.moderation.defs#reasonOther',
      'reason': '',
      'subject': {
        '$type': 'com.atproto.admin.defs#repoRef',
        'did': 'did:al:ice',
      },
    }, self.from_as1({
      'objectType': 'activity',
      'verb': 'flag',
      'object': 'did:al:ice',
    }, client=self.bs.client))

    # no object
    with self.assertRaises(ValueError):
      self.from_as1({
        'objectType': 'activity',
        'verb': 'flag',
        'actor': 'http://alice',
      })

  def test_from_as1_collection(self):
    self.assert_equals({
      '$type': 'app.bsky.graph.list',
      'name': 'My stuff',
      'description': 'its gud',
      'purpose': 'app.bsky.graph.defs#curatelist',
      'avatar': BLOB,
      'createdAt': '2001-02-03T04:05:06.000Z',
    }, self.from_as1({
      'objectType': 'collection',
      'id': 'http://list/id',
      'displayName': 'My stuff',
      'summary': 'its gud',
      'totalItems': 3,
      'image': 'https://pic',
      'published': '2001-02-03T04:05:06',
    }, blobs={'https://pic': BLOB}))

  def test_from_as1_add_to_collection(self):
    self.assert_equals({
      '$type': 'app.bsky.graph.listitem',
      'subject': 'did:bo:b',
      'list': 'at://did:al:ice/app.bsky.graph.list/tid',
      'createdAt': '2022-01-02T03:04:05.000Z'
    }, self.from_as1({
      'objectType': 'activity',
      'verb': 'add',
      'actor': 'did:al:ice',
      'object': 'did:bo:b',
      'target': 'at://did:al:ice/app.bsky.graph.list/tid',
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_quote_post_with_image(self, mock_get):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'late morning ...',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.recordWithMedia',
        'record': {
          '$type': 'app.bsky.embed.record',
          'record': {
            'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
            'cid': 'sydddddd',
          },
        },
        'media': {
          '$type': 'app.bsky.embed.images',
          'images': [{
            '$type': 'app.bsky.embed.images#image',
            'alt': '',
            'image': NEW_BLOB,
          }],
        },
      },
      'fooOriginalUrl': 'https://orig/post',
    }, self.from_as1({
      'objectType': 'note',
      'id': 'https://orig/post',
      'content': '<p>late morning ...<br><br>RE: </span><a href="https://makai.chaotic.ninja/notes/9stkybisvk">https://makai.chaotic.ninja/notes/9stkybisvk</a></p>',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://bsky.app/profile/did:x:y/post/ab',
      }],
      'image': [{
        'objectType': 'image',
        'url': NEW_BLOB_URL,
      }],
    }, client=self.bs.client, blobs={NEW_BLOB_URL: NEW_BLOB}),
    ignore=['fooOriginalText'])

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Ax%3Ay&collection=app.bsky.feed.post&rkey=ab')

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_quote_post_with_image_multiple_no_spark(self, _):
    quote = {
      'objectType': 'note',
      'content': 'late morning ...',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://bsky.app/profile/did:x:y/post/ab',
      }],
      'image': [NEW_BLOB_URL],
    }
    kwargs = {'client': self.bs.client, 'blobs': {NEW_BLOB_URL: NEW_BLOB}}

    self.assert_equals([{
      '$type': 'app.bsky.feed.post',
      'text': 'late morning ...',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.recordWithMedia',
        'record': {
          '$type': 'app.bsky.embed.record',
          'record': {
            'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
            'cid': 'sydddddd',
          },
        },
        'media': {
          '$type': 'app.bsky.embed.images',
          'images': [{
            '$type': 'app.bsky.embed.images#image',
            'alt': '',
            'image': NEW_BLOB,
          }],
        },
      },
      'fooOriginalText': 'late morning ...',
    }], self.from_as1(quote, multiple=True, **kwargs))

    with self.assertRaises(ValueError):
      self.from_as1(quote, out_type='so.sprk.feed.post', **kwargs)

  def test_from_as1_quote_of_non_bluesky_post_with_image_multiple_no_spark(self):
    quote = {
      'objectType': 'note',
      'content': 'late morning ...',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://orig/quoted',
      }],
      'image': [NEW_BLOB_URL],
    }

    self.assert_equals([{
      '$type': 'app.bsky.feed.post',
      'text': 'late morning ...',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.images',
        'images': [{
          '$type': 'app.bsky.embed.images#image',
          'alt': '',
          'image': NEW_BLOB,
        }],
      },
      'fooOriginalText': 'late morning ...',
    }], self.from_as1(quote, multiple=True, blobs={NEW_BLOB_URL: NEW_BLOB}))

    with self.assertRaises(ValueError):
      self.from_as1(quote, out_type='so.sprk.feed.post',
                    blobs={NEW_BLOB_URL: NEW_BLOB})

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_quote_post_with_image_out_type_postView(self, mock_get):
    got = self.from_as1({
      'objectType': 'note',
      'id': 'https://orig/post',
      'content': 'late morning',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://bsky.app/profile/did:x:y/post/ab',
      }],
      'image': [{
        'objectType': 'image',
        'url': NEW_BLOB_URL,
      }],
    }, client=self.bs.client, blobs={NEW_BLOB_URL: NEW_BLOB},
       out_type='app.bsky.feed.defs#postView')

    self.assertEqual({
      '$type': 'app.bsky.embed.recordWithMedia#view',
      'record': {
        '$type': 'app.bsky.embed.record#view',
        'record': {
          '$type': 'app.bsky.embed.record#viewRecord',
          'likeCount': None,
          'replyCount': None,
          'repostCount': None,
          'value': None,
        },
      },
      'media': {
        '$type': 'app.bsky.embed.images#view',
        'images': [{
          '$type': 'app.bsky.embed.images#viewImage',
          'thumb': NEW_BLOB_URL,
          'fullsize': NEW_BLOB_URL,
        }],
      },
    }, got['embed'])

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:x:y/app.bsky.feed.post/ab',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_quote_post_too_long(self, mock_get):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'Okay, The summertide event started off pretty boring for me. I think it gets better as time goes on. I especially like the screentime of Wanderer/Scara (Why I wanted to play in the first place-). Overall I think its pretty good, though a bit slow',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.record',
        'record': {
          'uri': 'at://did:x:y/app.bsky.feed.post/ab',
          'cid': 'sydddddd',
        },
      },
    }, self.from_as1({
      'objectType': 'note',
      'content': 'Okay, The summertide event started off pretty boring for me. I think it gets better as time goes on. I especially like the screentime of Wanderer/Scara (Why I wanted to play in the first place-). Overall I think its pretty good, though a bit slow<br><br>RE: <a href="https://social.atiusamy.com/notes/1234567890123456">https://social.atiusamy.com/notes/1234567890123456</a>',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://social.atiusamy.com/notes/1234567890123456',
        'id': 'at://did:x:y/app.bsky.feed.post/ab',
      }],
    }, client=self.bs.client), ignore=['fooOriginalText', 'fooOriginalUrl'])

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Ax%3Ay&collection=app.bsky.feed.post&rkey=ab')

  @patch.object(util.session, 'get')
  def test_from_as1_quote_post_from_link(self, mock_get):
    mock_get.side_effect = [
      requests_response({
        'did': 'did:x:y',
      }),
      requests_response({
        'uri': 'at://did:x:y/app.bsky.feed.post/3kzrdhahdcbc2',
        'cid': 'sydddddd',
        'value': {},
      }),
    ]

    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': 'Because I just randomly enabled bridging at some point, my first bluesky post is the middle of a project with no context. 😆\n',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.record',
        'record': {
          'uri': 'at://did:x:y/app.bsky.feed.post/3kzrdhahdcbc2',
          'cid': 'sydddddd',
        },
      },
    }, self.from_as1({
      'objectType': 'note',
      'content': '<p>Because I just randomly enabled bridging at some point, my first bluesky post is the middle of a project with no context. 😆</p><p><a href="https://bsky.app/profile/charlie.daft.games/post/3kzrdhahdcbc2"><span class="invisible">https://</span><span class="ellipsis">bsky.app/profile/charlie.daft.</span><span class="invisible">games/post/3kzrdhahdcbc2</span></a></p>',
    }, client=self.bs.client), ignore=['fooOriginalText', 'fooOriginalUrl'])

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Ax%3Ay&collection=app.bsky.feed.post&rkey=3kzrdhahdcbc2')

  def test_from_as1_last_line_bsky_profile_link_is_not_quote(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'text': 'bsky.app/profile/alic…',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'https://bsky.app/profile/alice.bsky.social',
        }],
        'index': {'byteStart': 0, 'byteEnd': 24},
      }],
    }, self.from_as1({
      'objectType': 'note',
      'content': '<a href="https://bsky.app/profile/alice.bsky.social">https://bsky.app/profile/alice.bsky.social</a>',
    }, client=self.bs.client, raise_=True), ignore=['fooOriginalText', 'fooOriginalUrl'])

  def test_from_as1_sensitive_default(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'labels': {
         '$type': 'com.atproto.label.defs#selfLabels',
         'values': [{'val' : 'graphic-media'}],
      },
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType' : 'note',
      'sensitive': True,
    }, dynamic_sensitive_labels = True))

  def test_from_as1_sensitive_keyword(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '[Im a label that contains nudity]\n\n',
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val' : 'nudity'}],
      },
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType' : 'note',
      'summary': 'Im a label that contains nudity',
      'sensitive': True,
    }, dynamic_sensitive_labels = True))

  def test_from_as1_sensitive_keyword_disabled(self):
    self.assert_equals({
      '$type': 'app.bsky.feed.post',
      'text': '[Im a label that contains porn or nsfw]\n\n',
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val' : 'graphic-media'}],
      },
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, self.from_as1({
      'objectType' : 'note',
      'summary': 'Im a label that contains porn or nsfw',
      'sensitive': True,
    }, dynamic_sensitive_labels = False))

  def test_from_as1_dm(self):
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello world',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'hello world',
    }, self.from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': 'hello world',
    }))

  def test_chat_from_as1_dm_ignore_inReplyTo(self):
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello world',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'hello world',
    }, self.from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': 'hello world',
      'inReplyTo': 'at://did:plc:abc/chat.bsky.convo.defs.messageView/123',
    }))

  def test_chat_from_as1_dm_long(self):
    long = 'X' * LEXRPC.defs['chat.bsky.convo.defs#messageInput']['properties']['text']['maxGraphemes']
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': long,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': long,
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:x:y/app.bsky.feed.post/ab',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_from_as1_dm_record_embed(self, mock_get):
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'embed': {
        '$type': 'app.bsky.embed.record',
        'record': {
          'uri': 'at://did:x:y/app.bsky.feed.post/ab',
          'cid': 'sydddddd',
        },
      },
      'fooOriginalText': 'hello',
    }, self.from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': 'hello',
      'attachments': [{
        'objectType': 'note',
        'url': 'https://example.com/post',
        'id': 'at://did:x:y/app.bsky.feed.post/ab',
      }],
    }, client=self.bs.client))

  def test_from_as1_dm_no_external_embed(self):
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'hello',
    }, self.from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': 'hello',
      'attachments': [{
        'objectType': 'article',
        'url': 'https://example.com/',
        'displayName': 'Example',
      }],
    }))

  def test_from_as1_dm_no_image_embed(self):
    self.assert_equals({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'fooOriginalText': 'hello',
    }, self.from_as1({
      'objectType': 'note',
      'actor': 'did:al:ice',
      'to': ['did:bo:b'],
      'content': 'hello',
      'image': [{
        'objectType': 'image',
        'url': 'https://example.com/pic.jpg',
      }],
    }))

  def test_from_as1_ignore_relative_urls(self):
    self.assertEqual({
      '$type': 'app.bsky.feed.post',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'tags': ['tweets'],
      'text': '32 Funniest Tweets Origin',
    }, from_as1({
      'objectType': 'note',
      'url': '/funny-may-tweets-online-msn/',
      'content': '32 Funniest Tweets <a href="/funny-tweets/">Origin</a>',
      'attachments': [{
          'url': '/blog/foo',
          'objectType': 'image',
          'mimeType': 'image/png',
        }],
      'image': [{
          'url': '/pic/bar',
          'mimeType': 'image/png',
          'objectType': 'image',
        }],
      'tags': [{
          'url': 'https://mastodon.social/tags/tweets',
          'displayName': '#tweets',
        }],
      'author': '/actor/Funny',
    }))

  def test_truncate(self):
    short = 'x' * 63
    long = 'x' * 65

    for input, expected in (
      (short, short),
      (long, short + '…'),
      # ('🇨🇾🇬🇭 bytes', '🇨🇾…'),  # TODO
    ):
      self.assertEqual(expected, self.from_as1({
        'objectType': 'person',
        'displayName': input,
      })['displayName'])

  def test_truncate_max_length_bytes(self):
    # app.bsky.feed.post text's maxLength is 3000 bytes. é is two bytes
    self.assertEqual('é' * 1497 + ' […]', Bluesky('unused').truncate(
      'é' * 1501, None, type='note', target_length=None))

  def test_to_as1_profile(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'username': 'han.dull',
      'displayName': 'Alice',
      'summary': 'hi there',
      'image': [{
        'url': NEW_BLOB_URL,
      }, {
        'objectType': 'featured',
        'url': OLD_BLOB_URL,
      }],
      'url': 'https://bsky.app/profile/han.dull',
    }, to_as1(ACTOR_PROFILE_BSKY, repo_did='did:plc:foo', repo_handle='han.dull'))

  def test_to_as1_post_proxy_links(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://alice.com/app.bsky.feed.post/123',
      'url': 'https://bsky.app/profile/alice.com/post/123',
      'urls': ['https://bsky.app/profile/alice.com/post/123', {
        'value': 'https://inst/note',
        'rel': 'canonical',
        'mimeType': 'application/activity+json',
      }, {
        'value': 'nostr:nevent123',
        'rel': 'alternate',
      }, {
        'value': 'https://wafrn/fediverse/post/123',
        'rel': 'alternate',
        'mimeType': 'application/activity+json',
      }],
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      **POST_BSKY,
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://inst/note',
          'rel': 'canonical',
          'mediaType': 'application/activity+json',
        }, {
          'href': 'nostr:nevent123',
          'rel': 'alternate',
        }, {
          # not proxy links
          'href': 'https://inst/alice',
          'rel': 'author',
        }, {
          'rel': 'alternate',
        }],
      },
      'fediverseId': 'https://wafrn/fediverse/post/123',
    }, uri='at://alice.com/app.bsky.feed.post/123'), ignore=['fooOriginalText', 'fooOriginalUrl'])

  def test_to_as1_post_fediverse_id_duplicates_meta_link(self):
    self.assert_equals({
      'objectType': 'note',
      'urls': [{
        'value': 'https://wafrn/fediverse/post/123',
        'rel': 'canonical',
        'mimeType': 'application/activity+json',
      }],
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      **POST_BSKY,
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://wafrn/fediverse/post/123',
          'rel': 'canonical',
          'mediaType': 'application/activity+json',
        }],
      },
      'fediverseId': 'https://wafrn/fediverse/post/123',
    }), ignore=['fooOriginalText', 'fooOriginalUrl'])

  def test_to_as1_profile_proxy_links(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'username': 'han.dull',
      'displayName': 'Alice',
      'summary': 'hi there',
      'url': 'https://bsky.app/profile/han.dull',
      'urls': ['https://bsky.app/profile/han.dull', {
        'value': 'https://inst/alice',
        'rel': 'canonical',
        'mimeType': 'application/activity+json',
      }],
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'community.lexicon.meta.links': {
        '$type': 'community.lexicon.meta.links',
        'links': [{
          'href': 'https://inst/alice',
          'rel': 'canonical',
          'mediaType': 'application/activity+json',
        }],
      },
    }, repo_did='did:plc:foo', repo_handle='han.dull'))

  def test_to_as1_profile_links_in_bio(self):
    self.assert_equals({
      'objectType': 'person',
      'summary': 'one <a href="http://li.nk/foo">li.nk/foo</a> two <a href="http://x.li.nk">x.li.nk</a> three <a href="https://www.li.nk/">li.nk</a>',
      'url': 'http://li.nk/foo',
      'urls': ['http://li.nk/foo', 'http://x.li.nk/', 'https://www.li.nk/'],
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'description': 'one http://li.nk/foo two x.li.nk three https://www.li.nk/',
    }))

  @patch.object(util.session, 'get', side_effect=[
    requests_response({
      'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
      'value': {
        '$type': 'app.bsky.actor.link',
        'url': 'https://alice.blog/',
        'title': 'My blog',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    }),
    requests_response(status=404),
    requests_response({
      'uri': 'at://did:plc:foo/app.bsky.actor.link/789',
      'value': {
        '$type': 'app.bsky.actor.link',
        'url': 'https://alice.shop/',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    }),
  ])
  def test_to_as1_profile_links(self, mock_get):
    self.assert_equals({
      'objectType': 'person',
      'id': 'at://did:plc:foo/app.bsky.actor.profile/self',
      'url': 'https://alice.com/',
      'urls': [
        'https://alice.com/',
        {
          'objectType': 'link',
          'id': 'at://did:plc:foo/app.bsky.actor.link/123',
          'author': 'did:plc:foo',
          'value': 'https://alice.blog/',
          'displayName': 'My blog',
          'published': '2022-01-02T03:04:05.000Z',
        },
        {
          'objectType': 'link',
          'id': 'at://did:plc:foo/app.bsky.actor.link/789',
          'author': 'did:plc:foo',
          'value': 'https://alice.shop/',
          'published': '2022-01-02T03:04:05.000Z',
        },
      ],
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'website': 'https://alice.com/',
      'links': [{
        'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }, {
        'uri': 'at://did:plc:foo/app.bsky.actor.link/456',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }, {
        'uri': 'at://did:plc:foo/app.bsky.actor.link/789',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }],
    }, uri='at://did:plc:foo/app.bsky.actor.profile/self', client=self.bs.client))

    self.assert_call(mock_get, 'com.atproto.repo.getRecord?repo=did%3Aplc%3Afoo&collection=app.bsky.actor.link&rkey=123')

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
    'value': {'$type': 'foo.bar.baz'},
  }))
  def test_to_as1_profile_links_unknown_record_type(self, _):
    for validate in True, False:
      with self.subTest(validate=validate):
        self.bs.client._validate = validate
        self.assert_equals({
          'objectType': 'person',
          'id': 'at://did:plc:foo/app.bsky.actor.profile/self',
        }, to_as1({
          '$type': 'app.bsky.actor.profile',
          'links': [{
            'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
            'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
          }],
        }, uri='at://did:plc:foo/app.bsky.actor.profile/self',
           client=self.bs.client))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
    'value': {
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.blog/',
      'createdAt': '2022-01-02T03:04:05.000Z',
    },
  }))
  def test_to_as1_profile_links_only_own_repo(self, mock_get):
    self.assert_equals({
      'objectType': 'person',
      'id': 'at://did:plc:foo/app.bsky.actor.profile/self',
      'url': 'https://alice.blog/',
      'urls': [{
        'objectType': 'link',
        'id': 'at://did:plc:foo/app.bsky.actor.link/123',
        'author': 'did:plc:foo',
        'value': 'https://alice.blog/',
        'published': '2022-01-02T03:04:05.000Z',
      }],
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'links': [{
        'uri': 'at://did:plc:other/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }, {
        'uri': 'at://did:plc:foo/app.bsky.feed.post/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }, {
        'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }],
    }, uri='at://did:plc:foo/app.bsky.actor.profile/self', client=self.bs.client))

    mock_get.assert_called_once()
    self.assert_call(mock_get, 'com.atproto.repo.getRecord?repo=did%3Aplc%3Afoo&collection=app.bsky.actor.link&rkey=123')

  def test_to_as1_profile_links_no_client(self):
    self.assert_equals({
      'objectType': 'person',
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'links': [{
        'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      }],
    }))

  def test_to_as1_profileViewDetailed_links(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:web:alice.com',
      'username': 'alice.com',
      'displayName': 'Alice',
      'summary': 'hi there',
      'image': [{'url': 'https://alice.com/alice.jpg'}],
      'url': 'https://bsky.app/profile/alice.com',
      'urls': [
        'https://bsky.app/profile/alice.com',
        {
          'objectType': 'link',
          'id': 'at://did:web:alice.com/app.bsky.actor.link/456',
          'author': 'did:web:alice.com',
          'value': 'https://alice.com',
          'displayName': 'Home',
        },
        {
          'objectType': 'link',
          'id': 'at://did:web:alice.com/app.bsky.actor.link/123',
          'author': 'did:web:alice.com',
          'value': 'https://alice.blog/',
          'displayName': 'My blog',
          'image': 'https://alice.blog/favicon.png',
        },
      ],
      'followers': {'totalItems': 456},
      'following': {'totalItems': 123},
    }, to_as1({
      **ACTOR_PROFILE_VIEW_DETAILED_BSKY,
      'links': [{
        'uri': 'at://did:web:alice.com/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
        'url': 'https://alice.blog/',
        'title': 'My blog',
        'icon': 'https://alice.blog/favicon.png',
      }, {
        'uri': 'at://did:web:alice.com/app.bsky.actor.link/456',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
        'url': 'https://alice.com',
        'title': 'Home',
      }],
    }))

  def test_to_as1_profileViewDetailed_single_link(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'username': 'alice.bsky.social',
      'url': 'https://bsky.app/profile/alice.bsky.social',
      'urls': [{
        'objectType': 'link',
        'id': 'at://did:plc:foo/app.bsky.actor.link/123',
        'author': 'did:plc:foo',
        'value': 'https://bsky.app/profile/alice.bsky.social',
        'displayName': 'Me',
      }],
    }, to_as1({
      '$type': 'app.bsky.actor.defs#profileViewDetailed',
      'did': 'did:plc:foo',
      'handle': 'alice.bsky.social',
      'links': [{
        'uri': 'at://did:plc:foo/app.bsky.actor.link/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
        'url': 'https://bsky.app/profile/alice.bsky.social',
        'title': 'Me',
      }],
    }))

  def test_to_as1_profile_escape_html_chars(self):
    self.assert_equals({
      'objectType': 'person',
      'summary': 'one &lt;two&gt; &lt;thr&amp;ee&gt;',
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'description': 'one <two> <thr&ee>',
    }))

  def test_to_as1_profile_whitespace_in_bio(self):
    # https://github.com/snarfed/bridgy-fed/issues/2675#issuecomment-5967794652
    self.assert_equals({
      'objectType': 'person',
      'summary': 'one <a href="http://li.nk/foo">li.nk/foo</a><br />&nbsp;&nbsp;two<br /><br />three',
      'url': 'http://li.nk/foo',
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'description': 'one http://li.nk/foo\n  two\n\nthree',
    }))

  def test_to_as1_profile_pronouns(self):
    self.assert_equals({
      'objectType': 'person',
      'pronouns': 'she/her',
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'pronouns': 'she/her',
    }))

  def test_to_as1_profile_handle_is_not_url(self):
    # https://github.com/snarfed/bridgy-fed/issues/2677
    self.assert_equals({
      'objectType': 'person',
      'username': 'alice.com',
      'url': 'https://bsky.app/profile/alice.com',
    }, to_as1({'$type': 'app.bsky.actor.profile'}, repo_handle='alice.com'))

  def test_to_as1_profile_uri(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'at://did/coll/id',
      'summary': 'one &lt;two&gt; &lt;thr&amp;ee&gt;',
    }, to_as1({
      '$type': 'app.bsky.actor.profile',
      'description': 'one <two> <thr&ee>',
    }, repo_did='nope', uri='at://did/coll/id'))

  def test_to_as1_profile_view(self):
    self.assert_equals({
      **ACTOR_AS,
      'username': 'alice.com',
      'url': 'https://bsky.app/profile/alice.com',
      'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
    }, to_as1(ACTOR_PROFILE_VIEW_BSKY))

  def test_to_as1_profile_view_email_address_in_description(self):
    self.assert_equals({
      **ACTOR_AS,
      'summary': 'ᵖᵒᵉᵗʳʸ • ᵃʳᵗ ♡︎ －<br />📩 hi＠gmail.com ',
    }, to_as1({
      **ACTOR_PROFILE_VIEW_BSKY,
        'description': 'ᵖᵒᵉᵗʳʸ • ᵃʳᵗ ♡︎ －\n📩 hi＠gmail.com ',
    }), ignore=('url', 'urls', 'username'))

  def test_to_as1_profile_view_detailed(self):
    self.assert_equals(ACTOR_AS_FOLLOW_COLLECTIONS,
                       to_as1(ACTOR_PROFILE_VIEW_DETAILED_BSKY),
                       ignore=('url', 'urls', 'username'))

  def test_to_as1_profile_no_repo_did_handle_or_pds(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Alice',
      'summary': 'hi there',
    }, to_as1(ACTOR_PROFILE_BSKY, repo_did=None, pds='http://foo'))
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'displayName': 'Alice',
      'summary': 'hi there',
    }, to_as1(ACTOR_PROFILE_BSKY, repo_did='did:plc:foo', pds=None))

  def test_to_as1_profile_no_authenticated_label_to_unlisted(self):
    self.assert_equals({
      'objectType': 'person',
      'displayName': 'Alice',
      'summary': 'hi there',
      'to': [{
        'objectType': 'group',
        'alias': '@unlisted',
      }],
    }, to_as1({
      **ACTOR_PROFILE_BSKY,
      'labels' : {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{
          'cts' : '1970-01-01T00:00:00.000Z',
          'neg' : False,
          'src' : 'did:...',
          'uri' : 'at://did:.../app.bsky.actor.profile/self',
          'val' : NO_UNAUTHENTICATED_LABEL,
        }],
      },
    }))

  def test_to_as1_profileView_no_authenticated_label_to_unlisted(self):
    got = to_as1({
      **ACTOR_PROFILE_VIEW_BSKY,
      'labels': [{
        'val': NO_UNAUTHENTICATED_LABEL,
      }],
    })
    self.assert_equals([{
      'objectType': 'group',
      'alias': '@unlisted',
    }], got['to'])

  def test_to_as1_profile_bot_label_to_service(self):
    got = to_as1({
      **ACTOR_PROFILE_BSKY,
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': BOT_LABEL}],
      },
    }, repo_did='did:plc:foo', repo_handle='han.dull')
    self.assertEqual('service', got['objectType'])

  def test_to_as1_profileView_bot_label_to_service(self):
    got = to_as1({
      **ACTOR_PROFILE_VIEW_BSKY,
      'labels': [{'val': BOT_LABEL}],
    })
    self.assertEqual('service', got['objectType'])

  def test_to_as1_spark_profile(self):
    self.assert_equals({
      'objectType': 'service',
      'id': 'did:plc:foo',
      'username': 'alice.com',
      'url': 'https://sprk.so/profile/alice.com',
      'displayName': 'Alice',
      'summary': 'hi there',
      'image': [
        {'url': NEW_BLOB_URL},
        {'url': OLD_BLOB_URL, 'objectType': 'featured'},
      ],
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      '$type': 'so.sprk.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'banner': OLD_BLOB,
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': BOT_LABEL}],
      },
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, repo_did='did:plc:foo', repo_handle='alice.com'))

  def test_to_as1_grain_profile(self):
    self.assert_equals({
      'objectType': 'person',
      'id': 'did:plc:foo',
      'username': 'alice.com',
      'url': 'https://grain.social/profile/alice.com',
      'displayName': 'Alice',
      'summary': 'hi there',
      'image': [{'url': NEW_BLOB_URL}],
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      '$type': 'social.grain.actor.profile',
      'displayName': 'Alice',
      'description': 'hi there',
      'avatar': NEW_BLOB,
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, repo_did='did:plc:foo', repo_handle='alice.com'))

  def test_to_as1_profile_bot_label_negated(self):
    got = to_as1({
      **ACTOR_PROFILE_VIEW_BSKY,
      'labels': [{'val': BOT_LABEL, 'neg': True}],
    })
    self.assertEqual('person', got['objectType'])

  def test_to_as1_post(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1(POST_BSKY))

  def test_to_as1_post_uri(self):
    self.assert_equals({
      'id': 'at://alice.com/app.bsky.feed.post/123',
      'url': 'https://bsky.app/profile/alice.com/post/123',
      'objectType': 'note',
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1(POST_BSKY, uri='at://alice.com/app.bsky.feed.post/123'))

  def test_to_as1_post_escape_html_chars(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'one &lt;two&gt; &lt;thr&ee&gt;',
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'one <two> <thr&ee>',
    }))

  def test_to_as1_post_escape_html_chars_with_facets(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'one &lt;two&gt; &lt;thr&ee&gt;',
      'tags': [{
        'objectType': 'article',
        'url': 'http://two',
        'displayName': 'e <two>',
        'startIndex': 2,
        'length': 13,
      }, {
        'objectType': 'mention',
        'url': 'https://bsky.app/profile/did:plc:ee',
        'displayName': 'ee',
        'startIndex': 24,
        'length': 2,
      }],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'one <two> <thr&ee>',
      'facets': [{
        'features': [{
          '$type': 'app.bsky.richtext.facet#link',
          'uri': 'http://two',
        }],
        'index': {'byteStart': 2, 'byteEnd': 9},
      }, {
        'features': [{
          '$type': 'app.bsky.richtext.facet#mention',
          'did': 'did:plc:ee',
        }],
        'index': {'byteStart': 15, 'byteEnd': 17},
      }],
    }))

  def test_to_as1_post_langs(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'My original post',
      'contentMap': {
        'en': 'My original post',
        'fr': 'My original post',
      },
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'My original post',
      'langs': ['en', 'fr'],
    }))

  def test_to_as1_post_langs_empty_text(self):
    self.assert_equals({
      'objectType': 'note',
      'contentMap': {'da': ''},
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': '',
      'langs': ['da'],
    }))

  def test_to_as1_post_view(self):
    self.assert_equals(POST_AS['object'], to_as1(POST_VIEW_BSKY))

  def test_to_as1_post_with_author(self):
    self.assert_equals(POST_AUTHOR_PROFILE_AS['object'], to_as1(POST_AUTHOR_BSKY))

  def test_to_as1_post_type_kwarg(self):
    post_bsky = copy.deepcopy(POST_AUTHOR_BSKY)
    type = post_bsky.pop('$type')
    del post_bsky['author']['$type']
    self.assert_equals(POST_AUTHOR_PROFILE_AS['object'], to_as1(post_bsky, type=type))

  def test_to_as1_post_with_image_no_repo_did(self):
    self.assert_equals(trim_nulls({
      **POST_AS_IMAGES['object'],
      'id': None,
      'image': None,
      'url': None,
    }), to_as1(POST_BSKY_IMAGES))

  def test_to_as1_post_with_image_repo_did(self):
    self.assert_equals(trim_nulls({
      **POST_AS_IMAGES['object'],
      'id': None,
      'url': None,
      'author': 'did:plc:foo',
    }), to_as1(POST_BSKY_IMAGES, repo_did='did:plc:foo'))

  def test_to_as1_post_with_image_blank_alt_text(self):
    record = copy.deepcopy(POST_BSKY_IMAGES)
    record['embed']['images'][0]['alt'] = ''

    expected = {
      **POST_AS_IMAGES['object'],
      'author': 'did:plc:foo',
      'id': None,
      'url': None,
      'image': [NEW_BLOB_URL],
    }

    self.assert_equals(trim_nulls(expected), to_as1(record, repo_did='did:plc:foo'))

  def test_to_as1_post_view_with_image(self):
    self.assert_equals(POST_AS_IMAGES['object'], to_as1(POST_VIEW_BSKY_IMAGES))

  def test_to_as1_post_with_image_aspect_ratio(self):
    self.assert_equals([{
      'url': NEW_BLOB_URL,
      'width': 480,
      'height': 640,
    }], to_as1({
      '$type': 'app.bsky.embed.images',
      'images': [{
        'image': NEW_BLOB,
        'aspectRatio': {'width': 480, 'height': 640},
      }],
    }, repo_did='did:plc:foo'))

  def test_to_as1_post_view_with_image_aspect_ratio(self):
    self.assert_equals([{
      'url': 'https://cdn.example/full.jpg',
      'width': 480,
      'height': 640,
    }], to_as1({
      '$type': 'app.bsky.embed.images#view',
      'images': [{
        'fullsize': 'https://cdn.example/full.jpg',
        'aspectRatio': {'width': 480, 'height': 640},
      }],
    }))

  def test_to_as1_post_with_gallery(self):
    self.assert_equals(trim_nulls({
      **POST_AS_GALLERY['object'],
      'id': None,
      'url': None,
      'author': 'did:plc:foo',
      'image': [{
        'url': NEW_BLOB_URL,
        # DEFAULT_ASPECT_RATIO
        'width': 1,
        'height': 1,
      }] * len(GALLERY_URLS),
    }), to_as1(POST_BSKY_GALLERY, repo_did='did:plc:foo'))

  def test_to_as1_post_view_with_gallery(self):
    self.assert_equals(POST_AS_GALLERY['object'], to_as1({
      **POST_VIEW_BSKY,
      'embed': EMBED_GALLERY_VIEW,
    }))

  def test_to_as1_gallery_embed(self):
    self.assert_equals([{
      'url': NEW_BLOB_URL,
      'width': 480,
      'height': 640,
    }], to_as1({
      '$type': 'app.bsky.embed.gallery',
      'items': [{
        '$type': 'app.bsky.embed.gallery#image',
        'alt': '',
        'image': NEW_BLOB,
        'aspectRatio': {'width': 480, 'height': 640},
      }],
    }, repo_did='did:plc:foo'))

  def test_to_as1_gallery_view_embed(self):
    self.assert_equals([{
      'url': 'https://cdn.example/full.jpg',
      'width': 480,
      'height': 640,
    }], to_as1({
      '$type': 'app.bsky.embed.gallery#view',
      'items': [{
        '$type': 'app.bsky.embed.gallery#viewImage',
        'fullsize': 'https://cdn.example/full.jpg',
        'alt': '',
        'thumbnail': 'https://cdn.example/thumb.jpg',
        'aspectRatio': {'width': 480, 'height': 640},
      }],
    }))

  def test_to_as1_post_facet_feature_null_type(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo bar',
      'tags': [{
        'displayName': 'bar',
        'startIndex': 4,
        'length': 3,
      }],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'foo bar',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{'$type': None}],
        'index': {'byteStart': 4, 'byteEnd': 7},
      }],
    }))

  def test_to_as1_post_ignores_non_spark_media_field(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'foo',
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'foo',
      'media': 'bar',
    }))

  def test_to_as1_spark_reply(self):
    self.assert_equals({
      'objectType': 'comment',
      'id': 'at://did:plc:foo/so.sprk.feed.reply/tid',
      'author': 'did:plc:foo',
      'content': 'I hereby reply to this',
      'published': '2008-08-08T03:04:05.000Z',
      'inReplyTo': [{
        'id': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
        'url': 'https://sprk.so/post/did:al:ice/parent-tid',
      }],
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'my alt text',
      }],
    }, to_as1({
      '$type': 'so.sprk.feed.reply',
      'text': 'I hereby reply to this',
      'createdAt': '2008-08-08T03:04:05.000Z',
      'reply': {
        'root': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': 'my+root+syd',
        },
        'parent': {
          'uri': 'at://did:al:ice/so.sprk.feed.post/parent-tid',
          'cid': 'my+parent+syd',
        },
      },
      'media': {
        '$type': 'so.sprk.media.image',
        'image': NEW_BLOB,
        'alt': 'my alt text',
      },
    }, repo_did='did:plc:foo', uri='at://did:plc:foo/so.sprk.feed.reply/tid'))

  def test_to_as1_grain_comment(self):
    self.assert_equals({
      'objectType': 'comment',
      'id': 'at://did:plc:alice/social.grain.comment/123',
      'author': 'did:plc:alice',
      'content': 'foo #bar',
      'inReplyTo': [{
        'id': 'at://did:bo:b/social.grain.gallery/gallery-tid',
        'url': 'https://grain.social/profile/did:bo:b/gallery/gallery-tid',
      }],
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'bar',
        'url': 'https://bsky.app/search?q=%23bar',
        'startIndex': 4,
        'length': 4,
      }],
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      '$type': 'social.grain.comment',
      'text': 'foo #bar',
      'facets': [{
        '$type': 'app.bsky.richtext.facet',
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': 'bar',
        }],
        'index': {
          'byteStart': 4,
          'byteEnd': 8,
        },
      }],
      'subject': 'at://did:bo:b/social.grain.gallery/gallery-tid',
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, uri='at://did:plc:alice/social.grain.comment/123', repo_did='did:plc:alice'))

  def test_to_as1_grain_comment_reply_to_comment(self):
    self.assert_equals({
      'objectType': 'comment',
      'id': 'at://did:plc:alice/social.grain.comment/123',
      'author': 'did:plc:alice',
      'content': 'foo',
      'inReplyTo': [{'id': 'at://did:bo:b/social.grain.comment/parent-tid'}],
      'published': '2007-07-07T03:04:05.000Z',
    }, to_as1({
      '$type': 'social.grain.comment',
      'text': 'foo',
      'subject': 'at://did:bo:b/social.grain.gallery/gallery-tid',
      'replyTo': 'at://did:bo:b/social.grain.comment/parent-tid',
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, uri='at://did:plc:alice/social.grain.comment/123', repo_did='did:plc:alice'))

  def test_to_as1_spark_post_with_images(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://did:plc:foo/so.sprk.feed.post/tid',
      'url': 'https://sprk.so/post/did:plc:foo/tid',
      'author': 'did:plc:foo',
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
      'image': POST_AS_IMAGES['object']['image'],
    }, to_as1(POST_SPARK_IMAGES, repo_did='did:plc:foo',
              uri='at://did:plc:foo/so.sprk.feed.post/tid'))

  def test_to_as1_spark_post_with_video(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://did:plc:foo/so.sprk.feed.post/tid',
      'url': 'https://sprk.so/post/did:plc:foo/tid',
      'author': 'did:plc:foo',
      'content': 'My original post',
      'published': '2007-07-07T03:04:05.000Z',
      'attachments': [{
        'objectType': 'video',
        'displayName': 'my alt text',
        'stream': {
          'url': NEW_BLOB_URL,
          'mimeType': 'video/mp4',
        },
      }],
    }, to_as1(POST_SPARK_VIDEO, repo_did='did:plc:foo',
              uri='at://did:plc:foo/so.sprk.feed.post/tid'))

  def test_to_as1_spark_post_facets_langs_labels_tags(self):
    self.assert_equals({
      'objectType': 'note',
      'author': 'did:plc:foo',
      'content': 'foo #bar',
      'contentMap': {'en': 'foo #bar'},
      'summary': 'Explicit or potentially disturbing media',
      'sensitive': True,
      'published': '2007-07-07T03:04:05.000Z',
      'image': [NEW_BLOB_URL],
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'bar',
        'url': 'https://bsky.app/search?q=%23bar',
        'startIndex': 4,
        'length': 4,
      }, {
        'objectType': 'hashtag',
        'displayName': 'baz',
        'url': 'https://bsky.app/search?q=%23baz',
      }],
    }, to_as1({
      '$type': 'so.sprk.feed.post',
      'caption': {
        'text': 'foo #bar',
        'facets': [{
          '$type': 'so.sprk.richtext.facet',
          'features': [{
            '$type': 'so.sprk.richtext.facet#tag',
            'tag': 'bar',
          }],
          'index': {
            'byteStart': 4,
            'byteEnd': 8,
          },
        }],
      },
      'media': {
        '$type': 'so.sprk.media.images',
        'images': [{'alt': '', 'image': NEW_BLOB}],
      },
      'langs': ['en'],
      'labels': {
        '$type': 'com.atproto.label.defs#selfLabels',
        'values': [{'val': 'graphic-media'}],
      },
      'tags': ['baz'],
      'createdAt': '2007-07-07T03:04:05.000Z',
    }, repo_did='did:plc:foo'))

  def test_to_as1_post_with_video(self):
    self.assert_equals(trim_nulls({
      **POST_AS_VIDEO['object'],
      'author': 'did:plc:foo',
      'id': None,
      'url': None,
    }), to_as1(POST_BSKY_VIDEO, repo_did='did:plc:foo'))

  def test_to_as1_post_with_video_no_repo_did(self):
    self.assert_equals(trim_nulls({
      **POST_AS_VIDEO['object'],
      'attachments': None,
      'id': None,
      'url': None,
    }), to_as1(POST_BSKY_VIDEO))

  def test_to_as1_post_view_with_video(self):
    expected = copy.deepcopy(POST_AS_VIDEO['object'])
    del expected['attachments'][0]['stream']['mimeType']
    self.assert_equals(expected, to_as1(POST_VIEW_BSKY_VIDEO, repo_did='did:plc:foo'))

  def test_to_as1_post_view_with_video_thumbnail(self):
    view = copy.deepcopy(POST_VIEW_BSKY_VIDEO)
    view['embed']['thumbnail'] = 'http://my/thumb.jpg'

    expected = copy.deepcopy(POST_AS_VIDEO['object'])
    expected['attachments'][0]['image'] = 'http://my/thumb.jpg'
    del expected['attachments'][0]['stream']['mimeType']
    self.assert_equals(expected, to_as1(view, repo_did='did:plc:foo'))

  def test_to_as1_feedViewPost(self):
    expected = copy.deepcopy(POST_AUTHOR_AS['object'])
    expected['author'].update({
      'url': 'https://bsky.app/profile/alice.com',
      'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
      'username': 'alice.com',
    })
    self.assert_equals(expected, to_as1(POST_FEED_VIEW_BSKY))

  def test_to_as1_reply(self):
    self.assert_equals(trim_nulls({
      **REPLY_AS['object'],
      'id': None,
      'url': None,
    }), to_as1(REPLY_BSKY))

  def test_to_as1_reply_to_non_bluesky(self):
    ref = {'uri': 'https://mas.to/post'}
    self.assert_equals({
      'objectType': 'comment',
      'id': 'at://did:al:ice/app.bsky.feed.post/tid',
      'url': 'https://bsky.app/profile/did:al:ice/post/tid',
      'content': 'a reply',
      'published': '2022-01-02T03:04:05.000Z',
      'inReplyTo': [{
        'id': 'https://mas.to/post',
        'url': 'https://mas.to/post',
      }],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'a reply',
      'createdAt': '2022-01-02T03:04:05.000Z',
      'reply': {
        '$type': 'app.bsky.feed.post#replyRef',
        'root': ref,
        'parent': ref,
      },
    }, uri='at://did:al:ice/app.bsky.feed.post/tid'))

  def test_to_as1_like_and_repost_non_bluesky(self):
    for type, verb in ('app.bsky.feed.like', 'like'), ('app.bsky.feed.repost', 'share'):
      with self.subTest(type=type):
        self.assert_equals({
          'objectType': 'activity',
          'verb': verb,
          'id': f'at://did:al:ice/{type}/123',
          'actor': 'did:al:ice',
          'object': 'https://mas.to/post',
        }, to_as1({
          '$type': type,
          'subject': {'uri': 'https://mas.to/post'},
        }, uri=f'at://did:al:ice/{type}/123', repo_did='did:al:ice'),
        ignore=['published'])

  def test_to_as1_reply_postView(self):
    self.assert_equals(REPLY_AS['object'], to_as1(REPLY_POST_VIEW_BSKY))

  def test_to_as1_repost(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'share',
      'object': 'at://did:al:ice/app.bsky.feed.post/tid',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1(REPOST_BSKY))

  def test_to_as1_repost_uri(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'share',
      'id': 'at://alice.com/app.bsky.feed.repost/123',
      'url': 'https://bsky.app/profile/did:al:ice/post/tid#reposted_by_alice.com',
      'object': 'at://did:al:ice/app.bsky.feed.post/tid',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1(REPOST_BSKY, uri='at://alice.com/app.bsky.feed.repost/123'))

  def test_to_as1_like_uri(self):
    self.assert_equals(LIKE_AS, to_as1(
      LIKE_BSKY, uri='at://alice.com/app.bsky.feed.like/123'))

  def test_to_as1_spark_like_and_repost(self):
    for type, verb, fragment in (
        ('so.sprk.feed.like', 'like', 'liked'),
        ('so.sprk.feed.repost', 'share', 'reposted'),
    ):
      with self.subTest(type=type):
        self.assert_equals({
          'objectType': 'activity',
          'verb': verb,
          'id': f'at://alice.com/{type}/123',
          'url': f'https://sprk.so/post/did:al:ice/tid#{fragment}_by_alice.com',
          'object': 'at://did:al:ice/so.sprk.feed.post/tid',
          'published': '2022-01-02T03:04:05.000Z',
        }, to_as1({
          '$type': type,
          'subject': {
            'uri': 'at://did:al:ice/so.sprk.feed.post/tid',
            'cid': 'sydddddd',
          },
          'createdAt': '2022-01-02T03:04:05.000Z',
        }, uri=f'at://alice.com/{type}/123'))

  def test_to_as1_grain_favorite(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'like',
      'id': 'at://alice.com/social.grain.favorite/123',
      'url': 'https://grain.social/profile/did:al:ice/gallery/tid#liked_by_alice.com',
      'object': 'at://did:al:ice/social.grain.gallery/tid',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1({
      '$type': 'social.grain.favorite',
      'subject': 'at://did:al:ice/social.grain.gallery/tid',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, uri='at://alice.com/social.grain.favorite/123'))

  def test_to_as1_listView(self):
    self.assert_equals({
      'objectType': 'service',
      'displayName': 'Mai Lyst',
      'id': 'at://did:al:ice/app.bsky.graph.list/987',
      'url': 'https://bsky.app/profile/did:al:ice/lists/987',
      'summary': 'a lyst',
      'image': 'https://cdn.bsky.app/lyst@jpeg',
      'author': {
        'objectType': 'person',
        'id': 'did:al:ice',
        'url': 'https://bsky.app/profile/alice.com',
        'username': 'alice.com',
        'image': [{'url': 'https://cdn.bsky.app/alice@jpeg'}]
      }
    }, to_as1({
      '$type': 'app.bsky.graph.defs#listView',
      'avatar': 'https://cdn.bsky.app/lyst@jpeg',
      'cid': 'sydddddd',
      'creator': {
        'avatar': 'https://cdn.bsky.app/alice@jpeg',
        'did': 'did:al:ice',
        'name': 'Alice',
        'handle': 'alice.com',
      },
      'description': 'a lyst',
      'indexedAt': '2023-11-06T21:08:33.376Z',
      'name': 'Mai Lyst',
      'purpose': 'app.bsky.graph.defs#curatelist',
      'uri': 'at://did:al:ice/app.bsky.graph.list/987',
    }))

  def test_to_as1_missing_objectType(self):
    with self.assertRaises(ValueError):
      to_as1({'foo': 'bar'})

  def test_to_as1_unknown_objectType(self):
    with self.assertRaises(ValueError):
      to_as1({'objectType': 'poll'})

  def test_to_as1_missing_type(self):
    with self.assertRaises(ValueError):
      to_as1({'foo': 'bar'})

  def test_to_as1_unknown_type(self):
    with self.assertRaises(ValueError):
      to_as1({'$type': 'app.bsky.foo'})

  def test_to_as1_embed(self):
    self.assert_equals(trim_nulls({
      **POST_AS_EMBED,
      'id': None,
      'url': None,
    }), to_as1(POST_BSKY_EMBED))

  def test_to_as1_embed_post_view(self):
    self.assert_equals(POST_AS_EMBED, to_as1(POST_VIEW_BSKY_EMBED))

  def test_to_as1_embed_post_view_thumb_url(self):
    post_bsky = copy.deepcopy(POST_VIEW_BSKY_EMBED)
    post_bsky['embed']['external']['thumb'] = 'http://thu/mb'

    post_as = copy.deepcopy(POST_AS_EMBED)
    post_as['attachments'][0]['image'] = 'http://thu/mb'
    self.assert_equals(post_as, to_as1(post_bsky))
    self.assert_equals(post_as, to_as1(post_bsky, repo_did='did:plc:foo',
                                       repo_handle='han.dull'),
                       ignore=['author'])

  def test_to_as1_embed_with_blobs(self):
    post_bsky = copy.deepcopy(POST_BSKY_EMBED)
    post_bsky['embed']['external']['thumb'] = NEW_BLOB

    post_as = copy.deepcopy(POST_AS_EMBED)
    del post_as['id']
    del post_as['url']

    # without repo_did/repo_handle
    self.assert_equals(post_as, to_as1(post_bsky))

    # with repo_did/repo_handle
    post_as['author'] = 'did:plc:foo'
    post_as['attachments'][0]['image'] = NEW_BLOB_URL
    self.assert_equals(
      post_as, to_as1(post_bsky, repo_did='did:plc:foo', repo_handle='han.dull'))

  def test_to_as1_embed_record(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'something to say',
      'attachments': [{
        'objectType': 'note',
        'id': 'at://did:al:ice/app.bsky.feed.post/tid',
        'url': 'https://bsky.app/profile/did:al:ice/post/tid',
      }],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'something to say',
      'embed': {
        '$type': 'app.bsky.embed.record',
        'record': {
          'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
          'cid': 'sydddddd',
        },
      },
    }))

  def test_to_as1_embed_record_bad_type(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'something to say',
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'something to say',
      'embed': {
        '$type': 'app.bsky.embed.record',
        'record': {
          # this is invalid, but we've seen it
          # https://console.cloud.google.com/errors/detail/CPe62PPy19yl0QE?project=bridgy-federated
          '$type': 'app.bsky.feed.defs#postView',
          'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
          'cid': 'sydddddd',
        },
      },
    }))

  def test_to_as1_embed_record_with_media(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'something to say',
      'author': 'did:plc:foo',
      'attachments': [{
        'objectType': 'note',
        'id': 'at://did:al:ice/app.bsky.feed.post/tid',
        'url': 'https://bsky.app/profile/did:al:ice/post/tid',
      }],
      'image': [NEW_BLOB_URL],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': 'something to say',
      'embed': {
        '$type': 'app.bsky.embed.recordWithMedia',
        'record': {
          '$type': 'app.bsky.embed.record',
          'record': {
            'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
            'cid': 'sydddddd',
          },
        },
        'media': {
          '$type': 'app.bsky.embed.images',
          'images': [{
            '$type': 'app.bsky.embed.images#image',
            'alt': '',
            'image': NEW_BLOB,
          }]
        }
      },
    }, repo_did='did:plc:foo'))

  def test_to_as1_embed_block(self):
    self.assertIsNone(to_as1({
      '$type': 'app.bsky.embed.record#viewBlocked',
      'uri': 'unused',
    }))

  def test_to_as1_facet_link_and_embed(self):
    self.assert_equals(trim_nulls({
      **POST_AS_EMBED,
      'id': None,
      'url': None,
      'tags': [TAG_LINK],
    }), to_as1(    {
      **POST_BSKY_EMBED,
      'facets': [FACET_LINK],
    }))

  def test_to_as1_facet_hashtag(self):
    self.assert_equals(NOTE_AS_TAG_HASHTAG, to_as1(POST_BSKY_FACET_HASHTAG))

  def test_to_as1_tags(self):
    self.assert_equals({
      'objectType': 'note',
      'content': '#hache-☕',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'foo',
        'url': 'https://bsky.app/search?q=%23foo',
      }, {
        'objectType': 'hashtag',
        'displayName': 'bar',
        'url': 'https://bsky.app/search?q=%23bar',
      }],
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': '#hache-☕',
      'tags': ['foo', 'bar']
    }))

  def test_to_as1_facet_hashtag_and_tags(self):
    expected = copy.deepcopy(NOTE_AS_TAG_HASHTAG)
    expected['tags'].append({
      'objectType': 'hashtag',
      'displayName': 'biff',
      'url': 'https://bsky.app/search?q=%23biff',
    })
    self.assert_equals(expected, to_as1({
      **POST_BSKY_FACET_HASHTAG,
      'tags': ['biff']
    }))

  def test_to_as1_facet_mention(self):
    expected = copy.deepcopy(NOTE_AS_TAG_MENTION_URL)
    expected['tags'][0]['displayName'] = '@you.com'
    self.assert_equals(expected, to_as1(POST_BSKY_FACET_MENTION),
                       ignore=['published'])

  def test_to_as1_facet_bad_index_inside_unicode_code_point(self):
    # byteStart points into the middle of a Unicode code point
    # https://bsky.app/profile/did:plc:2ythpj4pwwpka2ljkabouubm/post/3kkfszbaiic2g
    # https://discord.com/channels/1097580399187738645/1097580399187738648/1203118842516082848
    content = 'TIL: DNDEBUGはおいそれと外せない（問題が起こるので外そうとしていたけど思い直している）'

    self.assert_equals({
      'objectType': 'note',
      'published': '2007-07-07T03:04:05',
      'content': content,
      'tags': [{
        'objectType': 'article',
        'url': 'https://seclists.org/bugtraq/2018/Dec/46',
      }],
    }, to_as1({
       '$type' : 'app.bsky.feed.post',
       'text' : content,
       'createdAt' : '2007-07-07T03:04:05',
       'facets' : [{
         'features' : [{
           '$type' : 'app.bsky.richtext.facet#link',
           'uri' : 'https://seclists.org/bugtraq/2018/Dec/46',
         }],
         'index' : {
           'byteEnd' : 90,
           'byteStart' : 50,
         },
       }],
    }))

  def test_to_as1_facet_bad_index_inside_unicode_code_point_with_HTML_chars(self):
    # at://did:plc:tzqzv6rqydqmyz5pobqzz77z/app.bsky.feed.post/3lo222q6csc2k
    # https://console.cloud.google.com/errors/detail/CI-Jko6N4cGi5wE?project=bridgy-federated
    self.assert_equals({
      'content': '5월은 무슨 달?🧐\n롯데월드가 가정의 달 혜택을 가득 채운 달💕\n5월 할인혜택을 지금 확인해 보세요!!\ninstagram.com/p/DJDX-RkhyrG/…\n\n🏵️&lt;포켓몬 월드 어드벤처:스프링 캠프&gt;🏵️\n🏵️기간: 25.03.02 ~ 05.25\n\n#롯데월드포켓몬 #포켓몬월드어드벤처 #롯데월드봄시즌',
      'objectType': 'note',
      'published': '2025-04-30T14:48:08.109Z',
      'tags': [{
        'displayName': '롯데월드포켓몬',
        'objectType': 'hashtag',
        'startIndex': 142,
        'url': 'https://bsky.app/search?q=%23%EB%A1%AF%EB%8D%B0%EC%9B%94%EB%93%9C%ED%8F%AC%EC%BC%93%EB%AA%AC',
      }, {
        'displayName': '포켓몬월드어드벤처',
        'objectType': 'hashtag',
        'url': 'https://bsky.app/search?q=%23%ED%8F%AC%EC%BC%93%EB%AA%AC%EC%9B%94%EB%93%9C%EC%96%B4%EB%93%9C%EB%B2%A4%EC%B2%98',
      }]
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'text': '5월은 무슨 달?🧐\n롯데월드가 가정의 달 혜택을 가득 채운 달💕\n5월 할인혜택을 지금 확인해 보세요!!\ninstagram.com/p/DJDX-RkhyrG/…\n\n🏵️<포켓몬 월드 어드벤처:스프링 캠프>🏵️\n🏵️기간: 25.03.02 ~ 05.25\n\n#롯데월드포켓몬 #포켓몬월드어드벤처 #롯데월드봄시즌',
      'createdAt': '2025-04-30T14:48:08.109Z',
      'facets': [{
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': '롯데월드포켓몬',
        }],
        'index': {
          'byteEnd': 285,
          'byteStart': 263,
        }
      }, {
        'features': [{
          '$type': 'app.bsky.richtext.facet#tag',
          'tag': '포켓몬월드어드벤처',
        }],
        'index': {
          'byteEnd': 314,
          'byteStart': 286,
        }
      }],
    }))

  def test_to_as1_follow(self):
    self.assertEqual(FOLLOW_AS, to_as1(FOLLOW_BSKY, repo_did='did:al:ice'))

  def test_to_as1_block(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'block',
      'object': 'did:ev:e',
    }, to_as1({
      '$type': 'app.bsky.graph.block',
      'subject': 'did:ev:e',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }))

  def test_to_as1_spark_follow_and_block(self):
    for verb in 'follow', 'block':
      with self.subTest(verb=verb):
        self.assert_equals({
          'objectType': 'activity',
          'verb': verb,
          'id': f'at://did:al:ice/so.sprk.graph.{verb}/123',
          'object': 'did:bo:b',
          'actor': 'did:al:ice',
        }, to_as1({
          '$type': f'so.sprk.graph.{verb}',
          'subject': 'did:bo:b',
          'createdAt': '2022-01-02T03:04:05.000Z',
        }, uri=f'at://did:al:ice/so.sprk.graph.{verb}/123', repo_did='did:al:ice'))

  def test_to_as1_listblock(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'block',
      'id': 'at://did:al:ice/app.bsky.graph.listblock/123',
      'object': 'at://did:us:er/app.bsky.graph.list/456',
      'actor': 'did:al:ice',
    }, to_as1({
      '$type': 'app.bsky.graph.listblock',
      'subject': 'at://did:us:er/app.bsky.graph.list/456',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, uri='at://did:al:ice/app.bsky.graph.listblock/123', repo_did='did:al:ice'))

  def test_to_as1_blockedPost(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://did:al:ice/app.bsky.feed.post/123',
      'url': 'https://bsky.app/profile/did:al:ice/post/123',
      'author': 'did:al:ice',
      'blocked': True,
    }, to_as1({
      '$type' : 'app.bsky.feed.defs#blockedPost',
      'uri': 'at://did:al:ice/app.bsky.feed.post/123',
      'blocked': True,
      'blockedAuthor': {
        'did': 'did:al:ice',
      },
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/app.bsky.feed.post/tid',
    'cid': 'sydddddd',
    'value': {},
  }))
  def test_to_as1_repo_strongRef(self, _):
    self.assert_equals('at://did:al:ice/app.bsky.feed.post/123', to_as1({
      '$type' : 'com.atproto.repo.strongRef',
      'uri': 'at://did:al:ice/app.bsky.feed.post/123',
      'cid': 'sydddddd',
    }))

  def test_to_as1_repoRef(self):
    self.assert_equals('did:al:ice', to_as1({
      '$type' : 'com.atproto.admin.defs#repoRef',
      'did': 'did:al:ice',
    }))

  # https://docs.joinmastodon.org/spec/activitypub/#Flag
  def test_to_as1_createReport_post(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'flag',
      'actor': 'did:bo:b',
      'object': 'at://did:al:ice/app.bsky.feed.post/123',
      'content': 'Other: Please take a look at this user and their posts',
    }, to_as1({
      '$type': 'com.atproto.moderation.createReport#input',
      'reasonType': 'com.atproto.moderation.defs#reasonOther',
      'reason': 'Please take a look at this user and their posts',
      'subject': {
        '$type': 'com.atproto.repo.strongRef',
        'uri': 'at://did:al:ice/app.bsky.feed.post/123',
        'cid': 'syd',
      },
    }, repo_did='did:bo:b'))

  def test_to_as1_createReport_repo(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'flag',
      'object': 'did:al:ice',
    }, to_as1({
      '$type': 'com.atproto.moderation.createReport#input',
      'subject': {
        '$type': 'com.atproto.admin.defs#repoRef',
        'did': 'did:al:ice',
      },
      'reasonType': '',
    }))

  def test_to_as1_feed_generator(self):
    self.assert_equals({
      'objectType': 'service',
      'id': 'at://did:fo:o/app.bsky.feed.generator/123',
      'author': 'did:plc:foo',
      'generator': 'did:web:skyfeed.me',
      'displayName': 'skyfeeeed',
      'summary': 'its-a skyfeed a-me',
      'image': [{
        'url': NEW_BLOB_URL,
      }],
      'published': '2024-01-09T00:22:39.703Z',
      'url': 'https://bsky.app/profile/did:fo:o/feed/123',
      'urls': [
        'https://bsky.app/profile/did:fo:o/feed/123',
        'https://skyfeed.me/',
      ],
    }, to_as1({
      '$type': 'app.bsky.feed.generator',
      'did': 'did:web:skyfeed.me',
      'displayName': 'skyfeeeed',
      'description': 'its-a skyfeed a-me',
      'avatar': NEW_BLOB,
      'createdAt': '2024-01-09T00:22:39.703Z',
    }, uri='at://did:fo:o/app.bsky.feed.generator/123', repo_did='did:plc:foo'))

  def test_to_as1_feed_generator_no_uri_repo_did(self):
    self.assert_equals({
      'objectType': 'service',
      'generator': 'did:web:skyfeed.me',
      'displayName': 'skyfeeeed',
      'published': '2024-01-09T00:22:39.703Z',
      'url': 'https://skyfeed.me/',
    }, to_as1({
      '$type': 'app.bsky.feed.generator',
      'did': 'did:web:skyfeed.me',
      'displayName': 'skyfeeeed',
      'createdAt': '2024-01-09T00:22:39.703Z',
    }))

  def test_to_as1_list(self):
    self.assert_equals({
      'objectType': 'collection',
      'id': 'at://did:fo:o/app.bsky.graph.list/123',
      'author': 'did:plc:foo',
      'url': 'https://bsky.app/profile/did:fo:o/lists/123',
      'displayName': 'My stuff',
      'summary': 'its gud',
      'image': NEW_BLOB_URL,
      'published': '2001-02-03T04:05:06.000Z',
    }, to_as1({
      '$type': 'app.bsky.graph.list',
      'name': 'My stuff',
      'description': 'its gud',
      'purpose': 'app.bsky.graph.defs#curatelist',
      'avatar': NEW_BLOB,
      'createdAt': '2001-02-03T04:05:06.000Z',
    }, uri='at://did:fo:o/app.bsky.graph.list/123', repo_did='did:plc:foo'))

  def test_to_as1_listitem(self):
    self.assert_equals({
      'objectType': 'activity',
      'verb': 'add',
      'id': 'at://did:fo:o/app.bsky.graph.listitem/123',
      'actor': 'did:al:ice',
      'object': 'did:bo:b',
      'target': 'at://did:al:ice/app.bsky.graph.list/tid',
      'published': '2001-02-03T04:05:06.000Z',
    }, to_as1({
      '$type': 'app.bsky.graph.listitem',
      'subject': 'did:bo:b',
      'list': 'at://did:al:ice/app.bsky.graph.list/tid',
      'createdAt': '2001-02-03T04:05:06.000Z',
    }, uri='at://did:fo:o/app.bsky.graph.listitem/123', repo_did='did:al:ice'))

  def test_blob_to_url(self):
    # atproto dialect DAG-JSON
    self.assertIsNone(blob_to_url(blob={'foo': 'bar'}, repo_did='x', pds='y'))
    self.assertEqual(NEW_BLOB_URL, blob_to_url(blob=NEW_BLOB, repo_did='did:plc:foo'))

    # string base32-encoded CID in ref field
    cid_str = NEW_BLOB['ref']['$link']
    self.assertEqual(NEW_BLOB_URL, blob_to_url(blob={
      **NEW_BLOB,
      'ref': cid_str,
    }, repo_did='did:plc:foo'))

    # raw bytes CID in ref field
    self.assertEqual(NEW_BLOB_URL, blob_to_url(blob={
      **NEW_BLOB,
      'ref': bytes(CID.decode(cid_str)),
    }, repo_did='did:plc:foo'))

    # CID instance
    self.assertEqual(NEW_BLOB_URL, blob_to_url(blob={
      **NEW_BLOB,
      'ref': CID.decode(cid_str),
    }, repo_did='did:plc:foo'))

  def test_blob_cids(self):
    a, b = [{
      '$type': 'blob',
      'ref': {'$link': cid},
      'mimeType': 'image/png',
      'size': 9,
    } for cid in ('cid-a', 'cid-b')]

    for val, expected in (
        (None, set()),
        ('foo', set()),
        ({}, set()),
        ([], set()),
        ({'$type': 'com.example.foo', 'text': 'bar', 'n': 3}, set()),
        (a, {'cid-a'}),
        ({'avatar': a, 'banner': b}, {'cid-a', 'cid-b'}),
        ({'embed': {'images': [{'image': a}, {'image': b}]}}, {'cid-a', 'cid-b'}),
        ([[a], {'x': [b]}], {'cid-a', 'cid-b'}),
        ([a, {'x': a}], {'cid-a'}),
        # old style blobs don't have $type
        ({'image': {'cid': 'cid-a', 'mimeType': 'image/png'}}, set()),
    ):
      with self.subTest(val=val):
        self.assertEqual(expected, blob_cids(val))

  def test_blob_cid(self):
    cid = NEW_BLOB['ref']['$link']
    self.assertEqual(cid, blob_cid(NEW_BLOB))
    self.assertEqual(cid, blob_cid({**NEW_BLOB, 'ref': cid}))
    self.assertEqual(cid, blob_cid({**NEW_BLOB, 'ref': CID.decode(cid)}))
    self.assertEqual(cid, blob_cid({**NEW_BLOB, 'ref': bytes(CID.decode(cid))}))

  def test_to_as1_sensitive_content_warning(self):
    self.assert_equals({
      'objectType' : 'note',
      'sensitive': True,
      'summary': f'Sexually suggestive; Adult content',
    }, to_as1({
      '$type': 'app.bsky.feed.post',
      'labels' : {
         '$type' : 'com.atproto.label.defs#selfLabels',
         'values' : [
           {'val' : 'sexual'},
           {'val' : 'porn'},
         ],
      },
    }))

  def test_chat_to_as1_messageInput(self):
    self.assert_equals({
      'objectType': 'note',
      'content': 'hello world',
    }, to_as1({
      '$type': 'chat.bsky.convo.defs#messageInput',
      'text': 'hello world',
    }))

  def test_chat_to_as1_messageView(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://did:al:ice/chat.bsky.convo.defs.messageView/xyz',
      'author': 'did:al:ice',
      'content': 'hello world',
      'published': '2001-02-03T04:05:06.000Z',
      'to': ['?'],
    }, to_as1({
      '$type': 'chat.bsky.convo.defs#messageView',
      'rev': '5',
      'id': 'xyz',
      'text': 'hello world',
      'sender': {'did': 'did:al:ice'},
      'sentAt': '2001-02-03T04:05:06.000Z',
    }))

  def test_to_as1_webMonetization(self):
    self.assert_equals({
      'monetization': 'http://wal/let',
    }, to_as1({
      '$type': 'community.lexicon.payments.webMonetization',
      'address': 'http://wal/let',
    }))

  def test_to_as1_webMonetization_uri_author(self):
    self.assert_equals({
      'author': 'did:plc:alice',
      'monetization': 'http://wal/let',
    }, to_as1({
      '$type': 'community.lexicon.payments.webMonetization',
      'address': 'http://wal/let',
    }, uri='at://did:plc:alice/community.lexicon.payments.webMonetization/self'))

  def test_to_as1_link(self):
    self.assert_equals({
      'objectType': 'link',
      'id': 'at://did:plc:foo/app.bsky.actor.link/123',
      'author': 'did:plc:foo',
      'value': 'https://alice.blog/',
      'displayName': 'My blog',
      'image': NEW_BLOB_URL,
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1({
      '$type': 'app.bsky.actor.link',
      'url': 'https://alice.blog/',
      'title': 'My blog',
      'icon': NEW_BLOB,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, uri='at://did:plc:foo/app.bsky.actor.link/123', repo_did='did:plc:foo'))

  def test_to_as1_location_geo(self):
    self.assert_equals({
      'objectType': 'place',
      'displayName': 'the place',
      'latitude': 38.3004,
      'longitude': -76.50745,
    }, to_as1({
      '$type': 'community.lexicon.location.geo',
      'name': 'the place',
      'latitude': '38.3004',
      'longitude': '-76.50745',
      'altitude': '12',
    }))

  def test_to_as1_location_geo_bad_coordinates(self):
    self.assert_equals({
      'objectType': 'place',
      'displayName': 'the place',
    }, to_as1({
      '$type': 'community.lexicon.location.geo',
      'name': 'the place',
      'latitude': 'abc',
      'longitude': '',
    }))

  def test_to_as1_location_address(self):
    self.assert_equals({
      'objectType': 'place',
      'displayName': 'the place',
      'address': {
        'streetAddress': '123 Main St',
        'locality': 'Springfield',
        'region': 'OR',
        'postalCode': '97477',
        'country': 'US',
      },
    }, to_as1({
      '$type': 'community.lexicon.location.address',
      'name': 'the place',
      'street': '123 Main St',
      'locality': 'Springfield',
      'region': 'OR',
      'postalCode': '97477',
      'country': 'US',
    }))

  def test_to_as1_event(self):
    self.assert_equals({
      'objectType': 'event',
      'id': 'at://did:plc:foo/community.lexicon.calendar.event/123',
      'author': 'did:plc:foo',
      'url': 'http://example.com/event-xyz',
      'urls': [
        {'value': 'http://example.com/event-xyz'},
        {'displayName': 'Tickets', 'value': 'http://example.com/tickets'},
      ],
      'displayName': 'XYZ',
      'content': 'this event is gonna be great',
      'published': '2017-01-22T01:29:15.000Z',
      'startTime': '2017-07-13T00:30:00.000Z',
      'endTime': '2017-07-13T02:30:00.000Z',
      'location': [{
        'objectType': 'place',
        'displayName': 'the place',
        'latitude': 38.3004,
        'longitude': -76.50745,
      }, {
        'objectType': 'place',
        'url': 'http://other/place',
      }],
    }, to_as1({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'description': 'this event is gonna be great',
      'createdAt': '2017-01-22T01:29:15.000Z',
      'startsAt': '2017-07-13T00:30:00.000Z',
      'endsAt': '2017-07-13T02:30:00.000Z',
      'mode': 'community.lexicon.calendar.event#inperson',
      'status': 'community.lexicon.calendar.event#scheduled',
      'locations': [{
        '$type': 'community.lexicon.location.geo',
        'name': 'the place',
        'latitude': '38.3004',
        'longitude': '-76.50745',
      }, {
        '$type': 'community.lexicon.calendar.event#uri',
        'uri': 'http://other/place',
      }],
      'uris': [
        {'uri': 'http://example.com/event-xyz'},
        {'uri': 'http://example.com/tickets', 'name': 'Tickets'},
      ],
    }, uri='at://did:plc:foo/community.lexicon.calendar.event/123',
       repo_did='did:plc:foo'))

  def test_to_as1_event_minimal(self):
    self.assert_equals({
      'objectType': 'event',
      'displayName': 'XYZ',
      'published': '2017-01-22T01:29:15.000Z',
    }, to_as1({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'createdAt': '2017-01-22T01:29:15.000Z',
    }))

  def test_to_as1_event_address_location(self):
    self.assert_equals({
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
    }, to_as1({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'locations': [{
        '$type': 'community.lexicon.location.address',
        'name': 'the place',
        'street': '123 Main St',
        'locality': 'Springfield',
        'region': 'OR',
        'postalCode': '97477',
        'country': 'US',
      }],
    }))

  def test_to_as1_event_uri_location(self):
    self.assert_equals({
      'objectType': 'event',
      'displayName': 'XYZ',
      'location': {
        'objectType': 'place',
        'displayName': 'the place',
        'url': 'http://the/place',
      },
    }, to_as1({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'locations': [{
        '$type': 'community.lexicon.calendar.event#uri',
        'name': 'the place',
        'uri': 'http://the/place',
      }],
    }))

  def test_to_as1_event_media(self):
    self.assert_equals({
      'objectType': 'event',
      'author': 'did:plc:foo',
      'displayName': 'XYZ',
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'a thumb',
        'width': 800,
        'height': 600,
      }, {
        'objectType': 'featured',
        'url': OLD_BLOB_URL,
      }],
    }, to_as1({
      '$type': 'community.lexicon.calendar.event',
      'name': 'XYZ',
      'media': [{
        'role': 'thumbnail',
        'content': NEW_BLOB,
        'alt': 'a thumb',
        'aspect_ratio': {'width': 800, 'height': 600},
      }, {
        'role': 'header',
        'content': OLD_BLOB,
      }, {
        'role': 'thumbnail',
      }],
    }, repo_did='did:plc:foo'))

  def test_to_as1_rsvp(self):
    for status, verb in (
        ('going', 'rsvp-yes'),
        ('notgoing', 'rsvp-no'),
        ('interested', 'rsvp-interested'),
    ):
      with self.subTest(status=status):
        self.assert_equals({
          'objectType': 'activity',
          'verb': verb,
          'id': 'at://did:bo:b/community.lexicon.calendar.rsvp/456',
          'actor': 'did:bo:b',
          'object': 'at://did:al:ice/community.lexicon.calendar.event/123',
        }, to_as1({
          '$type': 'community.lexicon.calendar.rsvp',
          'subject': {
            'uri': 'at://did:al:ice/community.lexicon.calendar.event/123',
            'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
          },
          'status': f'community.lexicon.calendar.rsvp#{status}',
        }, uri='at://did:bo:b/community.lexicon.calendar.rsvp/456',
           repo_did='did:bo:b'))

  # https://codeberg.org/fediverse/fep/src/branch/main/fep/9967/fep-9967.md#vote-object
  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:al:ice/community.blacksky.assembly.statement/123',
    'cid': 'sydddddd',
    'value': {
      '$type': 'community.blacksky.assembly.statement',
      'conversation': {
        'uri': 'at://did:al:ice/community.blacksky.assembly.conversation/789',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      },
      'text': 'foo is best',
      'createdAt': '2022-01-02T03:04:05.000Z',
    },
  }))
  def test_to_as1_poll_vote(self, mock_get):
    vote = {
      '$type': 'community.blacksky.assembly.vote',
      'subject': {
        'uri': 'at://did:al:ice/community.blacksky.assembly.statement/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      },
      'value': -1,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }
    self.assert_equals({
      'objectType': 'vote',
      'id': 'at://did:bo:b/community.blacksky.assembly.vote/456',
      'author': 'did:bo:b',
      'inReplyTo': 'at://did:al:ice/community.blacksky.assembly.conversation/789',
      'displayName': 'foo is best',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1(vote, uri='at://did:bo:b/community.blacksky.assembly.vote/456',
              repo_did='did:bo:b', client=self.bs.client))

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Aal%3Aice&collection=community.blacksky.assembly.statement&rkey=123')

    for value in 0, 1:
      with self.subTest(value=value):
        self.assertIsNone(to_as1({**vote, 'value': value}, client=self.bs.client))

  def test_to_as1_poll_vote_no_client(self):
    self.assertIsNone(to_as1({
      '$type': 'community.blacksky.assembly.vote',
      'subject': {
        'uri': 'at://did:al:ice/community.blacksky.assembly.statement/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      },
      'value': -1,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }))

  @patch.object(util.session, 'get', return_value=requests_response({}))
  def test_to_as1_poll_vote_statement_not_found(self, mock_get):
    self.assertIsNone(to_as1({
      '$type': 'community.blacksky.assembly.vote',
      'subject': {
        'uri': 'at://did:al:ice/community.blacksky.assembly.statement/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      },
      'value': -1,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, client=Client(validate=False, requests_session=util.session)))
    mock_get.assert_called_once()

  def test_to_as1_conversation(self):
    self.assert_equals({
      'objectType': 'question',
      'id': 'at://did:al:ice/community.blacksky.assembly.conversation/123',
      'author': 'did:al:ice',
      'content': 'which is best?',
      'summary': 'more about it',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1({
      '$type': 'community.blacksky.assembly.conversation',
      'topic': 'which is best?',
      'description': 'more about it',
      'authRequired': True,
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, uri='at://did:al:ice/community.blacksky.assembly.conversation/123',
       repo_did='did:al:ice'))

  def test_to_as1_statement(self):
    self.assert_equals({
      'objectType': 'note',
      'id': 'at://did:bo:b/community.blacksky.assembly.statement/456',
      'author': 'did:bo:b',
      'displayName': 'foo is best',
      'inReplyTo': 'at://did:al:ice/community.blacksky.assembly.conversation/123',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1({
      '$type': 'community.blacksky.assembly.statement',
      'conversation': {
        'uri': 'at://did:al:ice/community.blacksky.assembly.conversation/123',
        'cid': 'bafyreie5737gdxlw5i64vzichcalba3z2v5n6icifvx5xytvske7mr3hpm',
      },
      'text': 'foo is best',
      'createdAt': '2022-01-02T03:04:05.000Z',
    }, uri='at://did:bo:b/community.blacksky.assembly.statement/456',
       repo_did='did:bo:b'))

  def test_to_as1_document(self):
    self.assert_equals({
      'objectType': 'article',
      'id': 'at://did:al:ice/site.standard.document/123',
      'author': 'did:al:ice',
      'url': 'https://example.com/post',
      'displayName': 'My Article',
      'summary': 'A brief description',
      'content': 'Full text content',
      'published': '2022-01-02T03:04:05.000Z',
      'updated': '2022-01-03T04:05:06.000Z',
      'tags': [{
        'objectType': 'hashtag',
        'displayName': 'python',
      }, {
        'objectType': 'hashtag',
        'displayName': 'web',
      }],
    }, to_as1({
      '$type': 'site.standard.document',
      'site': 'https://example.com',
      'path': '/post',
      'title': 'My Article',
      'description': 'A brief description',
      'textContent': 'Full text content',
      'publishedAt': '2022-01-02T03:04:05.000Z',
      'updatedAt': '2022-01-03T04:05:06.000Z',
      'tags': ['python', 'web'],
    }, uri='at://did:al:ice/site.standard.document/123', repo_did='did:al:ice'))

  def test_to_as1_document_minimal(self):
    self.assert_equals({
      'objectType': 'article',
      'url': 'https://example.com',
      'displayName': 'My Article',
      'published': '2022-01-02T03:04:05.000Z',
    }, to_as1({
      '$type': 'site.standard.document',
      'site': 'https://example.com',
      'title': 'My Article',
      'publishedAt': '2022-01-02T03:04:05.000Z',
    }))

  def test_to_as1_document_site_with_path(self):
    for site, path in (
        ('https://example.com/blog', '/post'),
        ('https://example.com/blog/', '/post'),
        ('https://example.com/blog', 'post'),
    ):
      with self.subTest(site=site, path=path):
        self.assert_equals({
          'objectType': 'article',
          'url': 'https://example.com/blog/post',
          'displayName': 'My Article',
        }, to_as1({
          '$type': 'site.standard.document',
          'site': site,
          'path': path,
          'title': 'My Article',
        }))

  def test_to_as1_document_no_site(self):
    self.assert_equals({
      'objectType': 'article',
      'displayName': 'Foo',
    }, to_as1({
      '$type': 'site.standard.document',
      'createdAt': '2026-03-27T22:06:18.148Z',
      'description': '',
      'title': 'Foo',
    }))

  def test_to_as1_document_site_at_uri_no_client(self):
    self.assert_equals({
      'objectType': 'article',
      'displayName': 'My Article',
    }, to_as1({
      '$type': 'site.standard.document',
      'site': 'at://did:plc:foo/site.standard.publication/abc123',
      'path': '/post',
      'title': 'My Article',
    }))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:plc:foo/site.standard.publication/abc123',
    'cid': 'sydddddd',
    'value': {
      '$type': 'site.standard.publication',
      'url': 'https://example.com',
      'name': 'My Blog',
    },
  }))
  def test_to_as1_document_site_at_uri(self, mock_get):
    self.assert_equals({
      'objectType': 'article',
      'url': 'https://example.com/post',
      'displayName': 'My Article',
    }, to_as1({
      '$type': 'site.standard.document',
      'site': 'at://did:plc:foo/site.standard.publication/abc123',
      'path': '/post',
      'title': 'My Article',
    }, client=self.bs.client))

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Aplc%3Afoo&collection=site.standard.publication&rkey=abc123')

  def test_to_as1_publication(self):
    self.assert_equals({
      'objectType': 'person',
      'author': 'did:plc:foo',
      'url': 'https://example.com',
      'displayName': 'My Blog',
      'summary': 'A blog about things',
    }, to_as1({
      '$type': 'site.standard.publication',
      'url': 'https://example.com',
      'name': 'My Blog',
      'description': 'A blog about things',
    }, repo_did='did:plc:foo'))

  @patch.object(util.session, 'get', return_value=requests_response({
    'uri': 'at://did:plc:foo/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
    'value': {
      '$type': 'app.bsky.feed.post',
      'text': 'hello world',
      'createdAt': '2022-01-02T03:04:05.000Z',
    },
  }))
  def test_to_as1_document_with_bskyPostRef(self, mock_get):
    self.assert_equals({
      'objectType': 'article',
      'url': 'https://example.com/post',
      'displayName': 'My Article',
      'published': '2022-01-02T03:04:05.000Z',
      'preview': {
        'objectType': 'note',
        'id': 'at://did:plc:foo/app.bsky.feed.post/abc123',
        'url': 'https://bsky.app/profile/did:plc:foo/post/abc123',
        'author': 'did:plc:foo',
        'content': 'hello world',
        'published': '2022-01-02T03:04:05.000Z',
      },
    }, to_as1({
      '$type': 'site.standard.document',
      'site': 'https://example.com',
      'path': '/post',
      'title': 'My Article',
      'publishedAt': '2022-01-02T03:04:05.000Z',
      'bskyPostRef': {
        'uri': 'at://did:plc:foo/app.bsky.feed.post/abc123',
        'cid': 'sydddddd',
      },
    }, client=self.bs.client))

    self.assert_call(
      mock_get,
      'com.atproto.repo.getRecord?repo=did%3Aplc%3Afoo&collection=app.bsky.feed.post&rkey=abc123')

  def test_constructor_access_token(self):
    bs = Bluesky('handull', pds_url=bluesky.DEFAULT_PDS, access_token='towkin')
    self.assertEqual({
      'accessJwt': 'towkin',
      'refreshJwt': None,
    }, bs.client.session)

  @patch.object(util.session, 'post')
  def test_constructor_app_password(self, mock_post):
    session = {
      'handle': 'real.han.dull',
      'did': 'did:plc:me',
      'accessJwt': 'towkin',
      'refreshJwt': 'reephrush',
    }
    mock_post.return_value = requests_response(session)

    bs = Bluesky('handull', pds_url=bluesky.DEFAULT_PDS, app_password='pazzwurd')
    bs.client  # trigger login
    self.assertEqual('real.han.dull', bs.handle)
    self.assertEqual('did:plc:me', bs.did)
    self.assertEqual(session, bs.client.session)

    mock_post.assert_called_once_with(
      'https://bsky.social/xrpc/com.atproto.server.createSession',
      json={'identifier': 'handull', 'password': 'pazzwurd'},
      data=None, auth=None,
      headers={
        'Content-Type': 'application/json',
        'User-Agent': util.user_agent,
      },
    )

  @patch.object(util.session, 'get', return_value=requests_response({'feed': []}))
  def test_constructor_auth(self, mock_get):
    auth = HTTPBasicAuth('user', 'pwd')
    bs = Bluesky('handull', pds_url=bluesky.DEFAULT_PDS, auth=auth)

    bs.get_activities()
    self.assert_call(mock_get, 'app.bsky.feed.getTimeline', auth=auth, headers={
      'Content-Type': 'application/json',
      'User-Agent': util.user_agent,
    })

  def test_from_auth_session(self):
    with ndb_client.context():
      auth = BlueskyAuth(id='did:plc:alice', pds_url='http://pds.com',
                         user_json=json_dumps({'handle': 'alice.bsky.social'}),
                         session={'accessJwt': 'towkin', 'refreshJwt': 'reephrush'})

    bs = Bluesky.from_auth(auth)
    self.assertEqual('alice.bsky.social', bs.handle)
    self.assertEqual('did:plc:alice', bs.did)
    self.assertEqual({'accessJwt': 'towkin', 'refreshJwt': 'reephrush'},
                     bs.client.session)
    self.assertIsNotNone(bs.client.session_callback)

  @patch('oauth_dropins.bluesky.oauth_client_for_pds',
         return_value=OAuth2Client(token_endpoint='https://un/used',
                                   client_id='unused', client_secret='unused'))
  def test_from_auth_oauth(self, mock_ocp):
    key = DPoPKey.generate()
    token = DPoPToken(access_token='towkin', _dpop_key=key)
    dpop_str = TokenSerializer().dumps(token)

    with ndb_client.context():
      auth = BlueskyAuth(id='did:plc:alice', pds_url='http://pds.com',
                         user_json=json_dumps({'handle': 'alice.bsky.social'}),
                         dpop_token=dpop_str)

    metadata = {'client_id': 'https://example.com/client-metadata.json'}
    bs = Bluesky.from_auth(auth, metadata)

    mock_ocp.assert_called_once_with(metadata, 'http://pds.com')
    self.assertEqual('alice.bsky.social', bs.handle)
    self.assertEqual('did:plc:alice', bs.did)
    got = bs.client.requests_kwargs['auth']
    self.assertIsInstance(got, StoredTokenAuth)
    self.assertEqual(auth, got.auth_entity)
    self.assertEqual(token, got.token)
    self.assertIsNone(bs.client.session_callback)

  @patch.object(util.session, 'get', return_value=requests_response({
    'did': 'did:plc:a',
    'handle': 'a.com',
  }))
  def test_constructor_pds_url(self, mock_get):
    bs = Bluesky('handull', pds_url='http://my.pds/')

    bs.get_actor('did:plc:alice')
    self.assertEqual(
      ('http://my.pds/xrpc/app.bsky.actor.getProfile?actor=did%3Aplc%3Aalice',),
      mock_get.call_args[0])

  @patch.object(util.session, 'get', return_value=requests_response({
    # DID doc
    'id': 'did:plc:alice',
    'service': [{
        'id': '#atproto_pds',
        'serviceEndpoint': 'https://pds.example',
    }],
  }))
  def test_constructor_did(self, mock_get):
    bs = Bluesky('al.ice', did='did:plc:alice')
    bs.client  # connect
    self.assertEqual('https://pds.example', bs.client.address)

    mock_get.assert_called_once_with(
      'https://plc.invalid/did:plc:alice',
      headers={'User-Agent': util.user_agent}, timeout=HTTP_TIMEOUT, stream=True)

  # DNS handle resolution (fails)
  @patch('dns.resolver.resolve')
  @patch.object(util.session, 'get', side_effect=[
    requests_response('did:plc:alice'),  # HTTPS handle resolution
    requests_response({  # DID doc
      'id': 'did:plc:alice',
      'service': [{
        'id': '#atproto_pds',
        'serviceEndpoint': 'https://pds.example',
      }],
    })])
  def test_constructor_handle(self, mock_get, mock_resolve):
    mock_resolve.side_effect = DNSException('nope')
    bs = Bluesky('al.ice')
    bs.client  # connect
    self.assertEqual('https://pds.example', bs.client.address)

    mock_get.assert_any_call('https://al.ice/.well-known/atproto-did')
    mock_get.assert_any_call(
      'https://plc.invalid/did:plc:alice',
      headers={'User-Agent': util.user_agent}, timeout=HTTP_TIMEOUT, stream=True)

  @patch.object(util.session, 'get')
  def test_get_activities_friends(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'cursor': 'timestamp::cid',
      'feed': [POST_FEED_VIEW_BSKY, REPOST_BSKY_FEED_VIEW_POST],
    })

    expected_repost = copy.deepcopy(REPOST_AS)
    expected_repost['actor']['username'] = 'bob.com'
    expected_repost['object']['id'] = \
      'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid'
    self.assert_equals([POST_AUTHOR_PROFILE_TAG_ID_AS, expected_repost],
                       self.bs.get_activities(group_id=FRIENDS))

    self.assert_call(mock_get, 'app.bsky.feed.getTimeline')

  @patch.object(util.session, 'get')
  def test_get_activities_activity_id(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'thread': THREAD_BSKY,
    })

    self.assert_equals([POST_AUTHOR_PROFILE_TAG_ID_AS],
                       self.bs.get_activities(activity_id='at://i.d'))
    self.assert_call(mock_get, 'app.bsky.feed.getPostThread?uri=at%3A%2F%2Fi.d&depth=1')

  def test_get_activities_bad_activity_id(self):
    with self.assertRaises(ValueError):
      self.bs.get_activities(activity_id='not_at_uri')

  @patch.object(util.session, 'get')
  def test_get_activities_self_user_id(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'cursor': 'timestamp::cid',
      'feed': [{'post': POST_AUTHOR_BSKY}],
    })

    self.assert_equals([POST_AUTHOR_PROFILE_TAG_ID_AS],
                       self.bs.get_activities(group_id=SELF, user_id='alice.com'))
    self.assert_call(mock_get, 'app.bsky.feed.getAuthorFeed?actor=alice.com')

  @patch.object(util.session, 'get')
  def test_get_activities_prefers_did(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'feed': [],
    })

    self.bs.did = 'did:al:ice'
    self.assert_equals([], self.bs.get_activities(group_id=SELF))
    self.assert_call(mock_get, 'app.bsky.feed.getAuthorFeed?actor=did%3Aal%3Aice')

  @patch.object(util.session, 'get')
  def test_get_activities_with_likes(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        'feed': [POST_FEED_VIEW_WITH_LIKES_BSKY],
      }),
      requests_response({
        'cursor': 'timestamp::cid',
        'uri': 'at://did:dy:d/app.bsky.feed.post/tid',
        'likes': [GET_LIKES_LIKE_BSKY]
      })
    ]

    cache = {}
    self.assert_equals(
      [POST_AUTHOR_PROFILE_WITH_LIKES_AS],
      self.bs.get_activities(fetch_likes=True, cache=cache)
    )
    self.assert_call(mock_get, 'app.bsky.feed.getTimeline')
    self.assert_call(mock_get,
        'app.bsky.feed.getLikes?uri=at%3A%2F%2Fdid%3Aal%3Aice%2Fapp.bsky.feed.post%2Ftid')
    self.assert_equals(1, cache.get('ABL at://did:al:ice/app.bsky.feed.post/tid'))

  @patch.object(util.session, 'get')
  def test_get_activities_with_reposts(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        'feed': [POST_FEED_VIEW_WITH_REPOSTS_BSKY],
      }),
      requests_response({
        'cursor': 'timestamp::cid',
        'uri': 'at://did:dy:d/app.bsky.feed.post/tid',
        'repostedBy': [ACTOR_PROFILE_VIEW_BSKY]
      })
    ]

    cache = {}
    self.assert_equals(
      [POST_AUTHOR_PROFILE_WITH_REPOSTS_AS],
      self.bs.get_activities(fetch_shares=True, cache=cache)
    )
    self.assert_call(mock_get, 'app.bsky.feed.getTimeline')
    self.assert_call(mock_get,
        'app.bsky.feed.getRepostedBy?uri=at%3A%2F%2Fdid%3Aal%3Aice%2Fapp.bsky.feed.post%2Ftid')
    self.assert_equals(1, cache.get('ABRP at://did:al:ice/app.bsky.feed.post/tid'))

  @patch.object(util.session, 'get')
  def test_get_activities_include_shares(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'cursor': 'timestamp::cid',
      'feed': [POST_FEED_VIEW_BSKY, REPOST_BSKY_FEED_VIEW_POST],
    })

    self.assert_equals(
      [POST_AUTHOR_PROFILE_TAG_ID_AS, REPOST_PROFILE_AS],
      self.bs.get_activities(include_shares=True)
    )

  @patch.object(util.session, 'get')
  def test_get_activities_with_replies(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        'feed': [POST_FEED_VIEW_WITH_REPLIES_BSKY],
      }),
      requests_response({
        'thread': THREAD_BSKY,
      })
    ]

    cache = {}
    self.assert_equals([THREAD_AS],
                       self.bs.get_activities(fetch_replies=True, cache=cache))
    self.assert_call(mock_get,'app.bsky.feed.getTimeline')
    self.assert_call(mock_get,
        'app.bsky.feed.getPostThread?uri=at%3A%2F%2Fdid%3Aal%3Aice%2Fapp.bsky.feed.post%2Ftid')
    self.assert_equals(1, cache.get('ABR at://did:al:ice/app.bsky.feed.post/tid'))

  @patch.object(util.session, 'get')
  def test_get_activities_with_replies_merges_into_cached_ancestors(self, mock_get):
    """replyCount only includes direct replies, not replies to replies.

    https://github.com/snarfed/bridgy/issues/1694
    """
    self.bs.client._validate = False

    root = POST_FEED_VIEW_WITH_REPLIES_BSKY['post']
    reply = REPLY_POST_VIEW_BSKY
    own_reply = {
      **REPLY_POST_VIEW_BSKY,
      'uri': 'at://did:al:ice/app.bsky.feed.post/tid3',
      'replyCount': 1,
    }
    nested = {
      **REPLY_POST_VIEW_BSKY,
      'uri': 'at://did:dy:d/app.bsky.feed.post/tid4',
    }

    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        # the real API doesn't include $type in feed items
        'feed': [{'post': own_reply}, {'post': root}],
      }),
      requests_response({
        'thread': {
          '$type': 'app.bsky.feed.defs#threadViewPost',
          'post': own_reply,
          'parent': {
            '$type': 'app.bsky.feed.defs#threadViewPost',
            'post': reply,
            'parent': {
              '$type': 'app.bsky.feed.defs#threadViewPost',
              'post': root,
            },
          },
          'replies': [{
            '$type': 'app.bsky.feed.defs#threadViewPost',
            'post': nested,
          }],
        },
      }),
    ]

    cache = {'ABR at://did:al:ice/app.bsky.feed.post/tid': 1}
    got_own_reply, got_root = self.bs.get_activities(fetch_replies=True, cache=cache)

    nested_as = {
      **THREAD_REPLY_AS,
      'id': 'tag:bsky.app:at://did:dy:d/app.bsky.feed.post/tid4',
      'url': 'https://bsky.app/profile/did:dy:d/post/tid4',
    }
    self.assert_equals({'items': [nested_as]}, got_own_reply['object']['replies'])

    expected_root = copy.deepcopy(THREAD_AS)
    expected_root['object']['replies'] = {
      'items': [{
        **THREAD_REPLY_AS,
        'id': 'tag:bsky.app:at://did:al:ice/app.bsky.feed.post/tid3',
        'url': 'https://bsky.app/profile/did:al:ice/post/tid3',
      }, THREAD_REPLY_AS, nested_as],
    }
    self.assert_equals(expected_root, got_root)

    self.assert_equals({
      'ABR at://did:al:ice/app.bsky.feed.post/tid': 1,
      'ABR at://did:al:ice/app.bsky.feed.post/tid3': 1,
    }, cache)
    self.assertEqual(2, mock_get.call_count)

  @patch.object(util.session, 'get')
  def test_get_activities_replies_starter_pack_view_basic(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        'feed': [POST_FEED_VIEW_WITH_REPLIES_BSKY],
      }),
      requests_response({
        'thread': {
          '$type': 'app.bsky.feed.defs#threadViewPost',
          'post': POST_VIEW_BSKY,
          'author': {'did': 'did:al:ice', 'handle': 'alice.com'},
          'record': {},
          'replies': [{
            '$type': 'app.bsky.feed.defs#threadViewPost',
            'post': {
              'uri': 'at://did:dy:d/app.bsky.feed.post/tid',
              'cid': 'sydddddd',
              'author': {'did': 'did:dy:d', 'handle': 'dy.d'},
              'record': {},
              'embed': STARTER_PACK_EMBED,
              'indexedAt': '2022-01-02T03:04:05.000Z',
            },
          }],
        },
      }),
    ]

    cache = {}
    got = self.bs.get_activities(fetch_replies=True, cache=cache)

    expected = copy.deepcopy(THREAD_AS)
    del expected['object']['replies']
    self.assert_equals([expected], got)

    self.assert_call(mock_get,'app.bsky.feed.getTimeline')
    self.assert_call(mock_get,
        'app.bsky.feed.getPostThread?uri=at%3A%2F%2Fdid%3Aal%3Aice%2Fapp.bsky.feed.post%2Ftid')
    self.assert_equals(1, cache.get('ABR at://did:al:ice/app.bsky.feed.post/tid'))

  @patch.object(util.session, 'get')
  def test_get_activities_replies_not_found_blocked(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        # 'cursor': 'timestamp::cid',
        'feed': [POST_FEED_VIEW_WITH_REPLIES_BSKY],
      }),
      requests_response({
        'thread': {
          **THREAD_BSKY,
          'replies': [{
            '$type': 'app.bsky.feed.defs#notFoundPost',
            'uri': 'at://did:bo:b/app.bsky.feed.post/reply',
            'notFound': True,
          }, {
            '$type': 'app.bsky.feed.defs#blockedPost',
            'uri': 'at://did:ev:e/app.bsky.feed.post/reply',
            'blocked': True,
            'author': {
              '$type': 'app.bsky.feed.defs#blockedAuthor',
              'did': 'did:ev:e',
            },
          }],
        },
      }),
    ]

    expected = copy.deepcopy(THREAD_AS)
    expected['object']['replies'] = {
      'items': [{
        'objectType': 'note',
        'id': 'tag:bsky.app:at://did:ev:e/app.bsky.feed.post/reply',
        'url': 'https://bsky.app/profile/did:ev:e/post/reply',
        'blocked': True,
      }],
    }
    self.assert_equals([expected], self.bs.get_activities(fetch_replies=True))

  @patch.object(util.session, 'get')
  def test_get_activities_skip_unknown_type(self, mock_get):
    self.bs.client._validate = False
    mock_get.side_effect = [
      requests_response({
        'cursor': 'timestamp::cid',
        'feed': [{'post': {
          **POST_VIEW_BSKY,
          'embed': STARTER_PACK_EMBED,
        }}],
      }),
    ]
    self.assert_equals([], self.bs.get_activities())

  @patch.object(util.session, 'get')
  def test_get_actor(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      **ACTOR_PROFILE_VIEW_BSKY,
      '$type': 'app.bsky.actor.defs#profileViewDetailed',
    })

    self.assert_equals({
      **ACTOR_AS,
      'url': 'https://bsky.app/profile/alice.com',
      'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
      'username': 'alice.com',
    }, self.bs.get_actor(user_id='me.com'))
    self.assert_call(mock_get, 'app.bsky.actor.getProfile?actor=me.com')

  @patch.object(util.session, 'get')
  def test_get_actor_default(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      **ACTOR_PROFILE_VIEW_BSKY,
      '$type': 'app.bsky.actor.defs#profileViewDetailed',
    })

    self.assert_equals({
      **ACTOR_AS,
      'url': 'https://bsky.app/profile/alice.com',
      'urls': ['https://bsky.app/profile/alice.com', 'https://alice.com/'],
      'username': 'alice.com',
    }, self.bs.get_actor())
    self.assert_call(mock_get, 'app.bsky.actor.getProfile?actor=did%3Ady%3Ad')

  @patch.object(util.session, 'get')
  def test_get_comment(self, mock_get):
    self.bs.client._validate = False
    mock_get.return_value = requests_response({
      'thread': THREAD_BSKY,
    })

    self.assert_equals(POST_AUTHOR_PROFILE_AS['object'],
                       self.bs.get_comment(comment_id='at://i.d'))
    self.assert_call(mock_get, 'app.bsky.feed.getPostThread?uri=at%3A%2F%2Fi.d&depth=1')

  def test_get_follows(self):
    self._test_get_follows_or_followers(self.bs.get_follows,
                                        'app.bsky.graph.getFollows')

  def test_get_followers(self):
    self._test_get_follows_or_followers(self.bs.get_followers,
                                        'app.bsky.graph.getFollowers')

  @patch('granary.bluesky.MAX_FOLLOWS', new=3)
  @patch.object(util.session, 'get')
  def _test_get_follows_or_followers(self, method, nsid, mock_get):
    field = 'followers' if nsid == 'app.bsky.graph.getFollowers' else 'follows'
    mock_get.side_effect = [
      requests_response({
        field: [{'did': 'did:alice'}, {'did': 'did:bob'}],
        'cursor': 'kerser',
      }),
      requests_response({
        field: [{'did': 'did:cindy'}, {'did': 'did:eve'}],
      }),
    ]

    self.bs.appview._validate = False
    self.assert_equals([
      {'objectType': 'person', 'id': 'did:alice'},
      {'objectType': 'person', 'id': 'did:bob'},
      {'objectType': 'person', 'id': 'did:cindy'},
    ], method())

    self.assert_call(mock_get, f'{nsid}?actor=did%3Ady%3Ad&limit=100',
                     service=bluesky.DEFAULT_APPVIEW)
    self.assert_call(mock_get, f'{nsid}?actor=did%3Ady%3Ad&cursor=kerser&limit=100',
                     service=bluesky.DEFAULT_APPVIEW)

  @patch.object(util.session, 'get', side_effect=[
    requests_response({
      'follows': [{'did': 'did:alice'}],
      'cursor': 'kerser',
    }),
    requests_response({
      'follows': [],
    }),
  ])
  def test_get_follows_to_end(self, mock_get):
    self.bs.appview._validate = False
    self.assert_equals([
      {'objectType': 'person', 'id': 'did:alice'},
    ], self.bs.get_follows())

    self.assert_call(
      mock_get, f'app.bsky.graph.getFollows?actor=did%3Ady%3Ad&limit=100',
      service=bluesky.DEFAULT_APPVIEW)
    self.assert_call(
      mock_get,
      f'app.bsky.graph.getFollows?actor=did%3Ady%3Ad&cursor=kerser&limit=100',
      service=bluesky.DEFAULT_APPVIEW)

  def test_post_id(self):
    for input, expected in [
        (None, None),
        ('', None),
        ('abc', None),
        ('http://foo', None),
        ('https://bsky.app/profile/foo', None),
        ('at://did:plc:foo', None),
        ('at://did:dy:d/po.s.t/tid', 'at://did:dy:d/po.s.t/tid'),
        ('https://bsky.app/profile/did:dy:d/post/tid',
         'at://did:dy:d/app.bsky.feed.post/tid'),
        ('https://sprk.so/profile/did:dy:d', None),
        ('https://sprk.so/post/did:dy:d/tid', 'at://did:dy:d/so.sprk.feed.post/tid'),
    ]:
      with self.subTest(input=input):
        self.assertEqual(expected, self.bs.post_id(input))

  @patch.dict(
    LEXRPC.defs['app.bsky.feed.post']['record']['properties']['text'],
    maxGraphemes=20)
  def test_preview_post(self):
    for content, expected in (
        ('foo ☕ bar', 'foo ☕ bar'),
        ('too long, will be ellipsized', 'too long, will […]'),
        ('<p>foo ☕ <a>bar</a></p>', 'foo ☕ bar'),
        # TODO
        # ('#Asdf ☕ bar', '<a href="http://foo.com/tags/Asdf">#Asdf</a> ☕ bar'),
        # @-mention
        # ('foo ☕ @alice.com', 'foo ☕ <a href="http://bsky.app/profile/alice.com">@alice.com</a>'),
        # ('link asdf.com', 'link <a href="http://asdf.com">asdf.com</a>'),
      ):
      with self.subTest(content=content, expected=expected):
        obj = copy.deepcopy(POST_AS['object'])
        obj['content'] = content
        got = self.bs.preview_create(obj)
        self.assertEqual('<span class="verb">post</span>:', got.description)
        self.assertEqual(expected, got.content)

  def test_preview_post_shortens_link_text(self):
    got = self.bs.preview_create({
      'objectType': 'note',
      'content': 'check <a href="https://example.com/a/long/path/to/a/post">https://example.com/a/long/path/to/a/post</a> #foo',
      'tags': [{'objectType': 'hashtag', 'displayName': 'foo'}],
    })
    self.assertEqual('check <a href="https://example.com/a/long/path/to/a/post">example.com/a/long/path/…</a> <a href="https://bsky.app/search?q=%23foo">#foo</a>', got.content)

  @patch.object(util.session, 'post')
  def test_create_post(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    post_as = {
      **POST_AS['object'],
      'url': 'http://orig',
    }
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(post_as, include_link=INCLUDE_LINK).content)

    post_bsky = {
      **POST_BSKY,
      'embed': {
        '$type': 'app.bsky.embed.external',
        'external': {
          '$type': 'app.bsky.embed.external#external',
          'description': '',
          'title': 'Original post on orig',
          'uri': 'http://orig',
        },
      },
    }
    del post_bsky['fooOriginalText']
    del post_bsky['fooOriginalUrl']

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': post_bsky,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  def test_create_post_shortens_link_text_facets_after(self, mock_post):
    # https://github.com/snarfed/bridgy/issues/2256
    self.bs.create({
      'objectType': 'note',
      'content': 'check <a href="https://example.com/a/long/path/to/a/post">https://example.com/a/long/path/to/a/post</a> #foo',
      'tags': [{'objectType': 'hashtag', 'displayName': 'foo'}],
    })

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': {
        '$type': 'app.bsky.feed.post',
        'text': 'check example.com/a/long/path/… #foo',
        'createdAt': '2022-01-02T03:04:05.000Z',
        'facets': [{
          '$type': 'app.bsky.richtext.facet',
          'features': [{
            '$type': 'app.bsky.richtext.facet#tag',
            'tag': 'foo',
          }],
          'index': {
            'byteStart': 34,
            'byteEnd': 38,
          },
        }, {
          '$type': 'app.bsky.richtext.facet',
          'features': [{
            '$type': 'app.bsky.richtext.facet#link',
            'uri': 'https://example.com/a/long/path/to/a/post',
          }],
          'index': {
            'byteStart': 6,
            'byteEnd': 33,
          },
        }],
      },
    })

  @patch.object(util.session, 'post')
  def test_update_post(self, mock_post):
    at_uri = 'at://did:dy:d/app.bsky.feed.post/abc123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    post_as = {
      **POST_AS['object'],
      'id': at_uri,
      'content': 'my updated post',
    }
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.update(post_as).content)

    post_bsky = {
      **POST_BSKY,
      'text': 'my updated post',
    }
    del post_bsky['fooOriginalText']
    del post_bsky['fooOriginalUrl']
    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.feed.post',
      'rkey': 'abc123',
      'record': post_bsky,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:dy:d/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  def test_update_reply_to_non_bluesky_validate_false(self, mock_post):
    self.bs.update({
      'objectType': 'comment',
      'id': 'at://did:dy:d/app.bsky.feed.post/abc123',
      'content': 'my updated reply',
      'inReplyTo': 'https://mas.to/post',
    }, validate=False)

    ref = {'uri': 'https://mas.to/post'}
    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.feed.post',
      'rkey': 'abc123',
      'validate': False,
      'record': {
        '$type': 'app.bsky.feed.post',
        'text': 'my updated reply',
        'createdAt': '2022-01-02T03:04:05.000Z',
        'reply': {
          '$type': 'app.bsky.feed.post#replyRef',
          'root': ref,
          'parent': ref,
        },
      },
    })

  def test_preview_update_post(self):
    post_as = {
      **POST_AS['object'],
      'id': 'at://did:dy:d/app.bsky.feed.post/abc123',
      'content': 'my updated post',
    }
    got = self.bs.preview_update(post_as)
    self.assertEqual('<span class="verb">update</span>:', got.description)
    self.assertEqual('my updated post', got.content)

  def test_update_missing_id_error(self):
    post_as = {
      **POST_AS['object'],
      'id': 'not-an-at-uri',
      'content': 'my updated post',
    }
    got = self.bs.update(post_as)
    self.assertTrue(got.abort)
    self.assertIn('not-an-at-uri', got.error_plain)

  def test_update_missing_incomplete_at_uri_error(self):
    post_as = {
      **POST_AS['object'],
      'id': 'at://did:plc:alice',
      'content': 'my updated post',
    }
    got = self.bs.update(post_as)
    self.assertTrue(got.abort)
    self.assertEqual('Expected full at:// URI in id, got at://did:plc:alice',
                     got.error_plain)

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_reply(self, mock_get, mock_post):
    post_at_uri = 'at://did:al:ice/app.bsky.feed.post/parent-tid'
    for in_reply_to in [post_at_uri,
                        'https://bsky.app/profile/did:al:ice/post/parent-tid']:
      with self.subTest(in_reply_to=in_reply_to):
        mock_get.return_value = requests_response({
          'uri': post_at_uri,
          'cid': 'reply+syd',
          'value': {},
        })
        reply_at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
        mock_post.return_value = requests_response({
          'uri': reply_at_uri,
          'cid': 'sydddddd',
        })

        self.assert_equals({
          'id': reply_at_uri,
          'url': 'https://bsky.app/profile/handull/post/abc123',
        }, self.bs.create({
          **REPLY_AS['object'],
          'inReplyTo': in_reply_to,
        }).content)

        reply_bsky = copy.deepcopy(REPLY_BSKY)
        reply_bsky['reply']['root']['cid'] = \
          reply_bsky['reply']['parent']['cid'] = 'reply+syd'
        del reply_bsky['fooOriginalText']
        del reply_bsky['fooOriginalUrl']
        self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
          'repo': self.bs.did,
          'collection': 'app.bsky.feed.post',
          'record': reply_bsky,
        })

  def test_create_unsupported_type_escapes_html(self):
    result = self.bs.create({'objectType': 'activity', 'verb': '<b>'})
    self.assertEqual('Cannot publish type=activity, verb=&lt;b&gt; to Bluesky',
                     result.error_html)

  def test_create_reply_to_non_bluesky_error(self):
    resp = self.bs.create({
      **REPLY_AS['object'],
      'inReplyTo': 'https://snarfed.org/post',
    })
    self.assertTrue(resp.abort)
    self.assertEqual("inReplyTo [{'id': 'https://snarfed.org/post'}] doesn't look like Bluesky/ATProto", resp.error_plain)
    self.assertEqual('inReplyTo [{&#39;id&#39;: &#39;<a href="https://snarfed.org/post">snarfed.org/post</a>&#39;}] doesn&#39;t look like Bluesky/ATProto', resp.error_html)

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  @patch.object(util.session, 'get')
  def test_create_reply_to_non_bluesky_validate_false(self, mock_get, mock_post):
    self.assert_equals({
      'id': 'at://did:plc:me/app.bsky.feed.post/abc123',
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create({
      **REPLY_AS['object'],
      'inReplyTo': 'https://snarfed.org/post',
    }, validate=False).content)

    mock_get.assert_not_called()
    ref = {'uri': 'https://snarfed.org/post'}
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'validate': False,
      'record': {
        '$type': 'app.bsky.feed.post',
        'text': 'I hereby reply to this',
        'createdAt': '2008-08-08T03:04:05.000Z',
        'reply': {
          '$type': 'app.bsky.feed.post#replyRef',
          'root': ref,
          'parent': ref,
        },
      },
    })

  def test_preview_reply(self):
    for in_reply_to in ['at://did:al:ice/app.bsky.feed.post/parent-tid',
                        'https://bsky.app/profile/did:al:ice/post/parent-tid']:
      with self.subTest(in_reply_to=in_reply_to):
        preview = self.bs.preview_create({
          **REPLY_AS['object'],
          'inReplyTo': in_reply_to,
        })
        self.assertIn('<span class="verb">reply</span> to <a href="https://bsky.app/profile/did:al:ice/post/parent-tid">this post</a>:', preview.description)
        self.assert_equals('I hereby reply to this', preview.content)

  # TODO: requires detecting and discarding non-atproto inReplyTo in from_as1
  # @patch.object(util.session, 'post')
  # def test_create_non_atproto_reply(self, mock_post):
  #   at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
  #   mock_post.return_value = requests_response({'uri': at_uri})

  #   self.assert_equals({
  #     'id': at_uri,
  #     'url': 'https://bsky.app/profile/handull/post/abc123',
  #   }, self.bs.create({
  #     'objectType': 'note',
  #     'content': 'I hereby reply to this',
  #     'inReplyTo': 'https://twitter.com/ugh',
  #   }).content)

  #   self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
  #     'repo': self.bs.did,
  #     'collection': 'app.bsky.feed.post',
  #     'record': POST_BSKY,
  #   })

  #   got = self.bs.create({
  #     'content': 'foo ☕ bar',
  #     'inReplyTo': [{'url': 'http://not/atproto'}],
  #   })
  #   self.assert_equals(POST, got.content, got)

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_like(self, mock_get, mock_post):
    mock_get.return_value = requests_response({
      'uri': LIKE_AS['object'],
      'cid': 'sydddddd',
      'value': {},
    })
    mock_post.return_value = requests_response({
      'uri': LIKE_AS['id'],
      'cid': 'sydddddd',
    })

    self.assert_equals({
      'id': LIKE_AS['id'],
      'url': 'https://bsky.app/profile/did:al:ice/post/tid/liked-by',
    }, self.bs.create(LIKE_AS).content)

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.like',
      'record': LIKE_BSKY,
    })

  def test_preview_like(self):
    preview = self.bs.preview_create(LIKE_AS)
    self.assertIn('<span class="verb">like</span> <a href="https://bsky.app/profile/did:al:ice/post/tid">this post</a>.', preview.description)

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_update_like(self, mock_get, mock_post):
    like = {
      **LIKE_AS,
      'id': 'at://did:dy:d/app.bsky.feed.like/123'
    }
    mock_get.return_value = requests_response({
      'uri': like['object'],
      'cid': 'sydddddd',
      'value': {},
    })
    mock_post.return_value = requests_response({
      'uri': like['id'],
      'cid': 'sydddddd',
    })

    got = self.bs.update(like)
    self.assert_equals({
      'id': like['id'],
      'url': 'https://bsky.app/profile/did:al:ice/post/tid/liked-by',
    }, got.content)

    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.feed.like',
      'rkey': '123',
      'record': LIKE_BSKY,
    })

  def test_preview_update_like(self):
    preview = self.bs.preview_update({
      **LIKE_AS,
      'id': 'at://did:dy:d/app.bsky.feed.like/123'
    })
    self.assertIn('<span class="verb">update</span> <a href="https://bsky.app/profile/did:al:ice/post/tid">this post</a>.', preview.description)

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_repost(self, mock_get, mock_post):
    mock_get.return_value = requests_response({
      'uri': REPOST_AS['object']['id'],
      'cid': 'repost+syd',
      'value': {},
    })
    at_uri = 'at://alice.com/app.bsky.feed.repost/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:al:ice/post/tid/reposted-by',
    }, self.bs.create(REPOST_AS).content)

    repost_bsky = copy.deepcopy(REPOST_BSKY)
    repost_bsky['subject']['cid'] = 'repost+syd'
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.repost',
      'record': repost_bsky,
    })

  def test_preview_repost(self):
    preview = self.bs.preview_create(REPOST_AS)
    self.assertIn('<span class="verb">repost</span> <a href="https://bsky.app/profile/alice.com/post/tid">this post</a>.', preview.description)

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_update_repost(self, mock_get, mock_post):
    mock_get.return_value = requests_response({
      'uri': REPOST_AS['object']['id'],
      'cid': 'repost+syd',
      'value': {},
    })
    at_uri = 'at://did:dy:d/app.bsky.feed.repost/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    repost_as = {**REPOST_AS, 'id': at_uri}
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:al:ice/post/tid/reposted-by',
    }, self.bs.update(repost_as).content)

    repost_bsky = copy.deepcopy(REPOST_BSKY)
    repost_bsky['subject']['cid'] = 'repost+syd'
    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.feed.repost',
      'rkey': '123',
      'record': repost_bsky,
    })

  def test_preview_update_repost(self):
    repost_as = {
      **REPOST_AS,
      'id': 'at://did:dy:d/app.bsky.feed.repost/123',
    }
    preview = self.bs.preview_update(repost_as)
    self.assertIn('<span class="verb">update</span> <a href="https://bsky.app/profile/alice.com/post/tid">this post</a>.', preview.description)

  def test_preview_follow_profile_url(self):
    preview = self.bs.preview_create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': 'https://bsky.app/profile/alice.com',
    })
    self.assertIn('<span class="verb">follow</span> <a href="https://bsky.app/profile/alice.com">this user</a>.', preview.description)

  def test_preview_follow_did(self):
    preview = self.bs.preview_create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': 'did:web:bob.com',
    })
    self.assertIn('<span class="verb">follow</span> <a href="https://bsky.app/profile/did:web:bob.com">this user</a>.', preview.description)

  def test_preview_follow_missing_object(self):
    preview = self.bs.preview_create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': {},
    })
    self.assertTrue(preview.abort)
    self.assertIn('Could not find a user to follow', preview.error_plain)
    self.assertIn('Could not find a user to <a href="http://indiewebcamp.com/follow">follow</a>', preview.error_html)

  @patch.object(util.session, 'post')
  def test_create_follow_did(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.graph.follow/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': 'did:web:bob.com',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com/followers',
    }, result.content)

  @patch.object(util.session, 'post')
  def test_create_follow_at_uri(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.graph.follow/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': 'at://did:web:bob.com',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com/followers',
    }, result.content)

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.graph.follow/123',
    'cid': 'sydddddd',
  }))
  def test_create_activities_non_bluesky_validate_false(self, mock_post):
    for verb, collection, object, subject in (
        ('follow', 'app.bsky.graph.follow', 'https://mas.to/users/bob',
         'https://mas.to/users/bob'),
        ('block', 'app.bsky.graph.block', 'https://mas.to/users/bob',
         'https://mas.to/users/bob'),
        ('like', 'app.bsky.feed.like', 'https://mas.to/post',
         {'uri': 'https://mas.to/post'}),
        ('share', 'app.bsky.feed.repost', 'https://mas.to/post',
         {'uri': 'https://mas.to/post'}),
    ):
      with self.subTest(verb=verb):
        result = self.bs.create({
          'objectType': 'activity',
          'verb': verb,
          'object': object,
        }, validate=False)
        self.assertEqual({
          'id': 'at://did:plc:me/app.bsky.graph.follow/123',
          'url': object,
        }, result.content)

        self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
          'repo': self.bs.did,
          'collection': collection,
          'validate': False,
          'record': {
            '$type': collection,
            'subject': subject,
            'createdAt': '2022-01-02T03:04:05.000Z',
          },
        })

  def test_create_follow_missing_object(self):
    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'follow',
      'object': {},
    })
    self.assertTrue(result.abort)
    self.assertIn('Could not find a user to follow', result.error_plain)
    self.assertIn('Could not find a user to <a href="http://indiewebcamp.com/follow">follow</a>', result.error_html)

  @patch.object(util.session, 'post')
  def test_update_follow(self, mock_post):
    at_uri = 'at://did:dy:d/app.bsky.graph.follow/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.update({
      'objectType': 'activity',
      'verb': 'follow',
      'id': at_uri,
      'object': 'did:web:bob.com',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com/followers',
    }, result.content)

    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.graph.follow',
      'rkey': '123',
      'record': {
        '$type': 'app.bsky.graph.follow',
        'subject': 'did:web:bob.com',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    })

  def test_preview_update_follow(self):
    preview = self.bs.preview_update({
      'objectType': 'activity',
      'verb': 'follow',
      'id': 'at://did:dy:d/app.bsky.graph.follow/123',
      'object': 'did:web:bob.com',
    })
    self.assertIn('<span class="verb">update</span> <a href="https://bsky.app/profile/did:web:bob.com">this user</a>.', preview.description)

  def test_preview_block_did(self):
    preview = self.bs.preview_create({
      'objectType': 'activity',
      'verb': 'block',
      'object': 'did:web:bob.com',
    })
    self.assertIn('<span class="verb">block</span> <a href="https://bsky.app/profile/did:web:bob.com">this user</a>.', preview.description)

  def test_preview_block_missing_object(self):
    preview = self.bs.preview_create({
      'objectType': 'activity',
      'verb': 'block',
      'object': {},
    })
    self.assertTrue(preview.abort)
    self.assertIn('Could not find a user to block', preview.error_plain)
    self.assertIn('Could not find a user to <a href="http://indiewebcamp.com/block">block</a>', preview.error_html)

  @patch.object(util.session, 'post')
  def test_create_block_did(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.graph.block/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'block',
      'object': 'did:web:bob.com',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com',
    }, result.content)

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.graph.block',
      'record': {
        '$type': 'app.bsky.graph.block',
        'subject': 'did:web:bob.com',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    })

  @patch.object(util.session, 'post')
  def test_create_block_list(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.graph.listblock/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'block',
      'object': 'at://did:web:bob.com/app.bsky.graph.list/456',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com/lists/456',
    }, result.content)

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.graph.listblock',
      'record': {
        '$type': 'app.bsky.graph.listblock',
        'subject': 'at://did:web:bob.com/app.bsky.graph.list/456',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    })

  @patch.object(util.session, 'post')
  def test_update_block(self, mock_post):
    at_uri = 'at://did:dy:d/app.bsky.graph.block/123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    result = self.bs.update({
      'objectType': 'activity',
      'verb': 'block',
      'id': at_uri,
      'object': 'did:web:bob.com',
    })
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/did:web:bob.com',
    }, result.content)

    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.graph.block',
      'rkey': '123',
      'record': {
        '$type': 'app.bsky.graph.block',
        'subject': 'did:web:bob.com',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
    })

  def test_preview_update_block(self):
    preview = self.bs.preview_update({
      'objectType': 'activity',
      'verb': 'block',
      'id': 'at://did:dy:d/app.bsky.graph.block/123',
      'object': 'did:web:bob.com',
    })
    self.assertIn('<span class="verb">update</span> <a href="https://bsky.app/profile/did:web:bob.com">this user</a>.', preview.description)

  def test_create_block_missing_object(self):
    result = self.bs.create({
      'objectType': 'activity',
      'verb': 'block',
      'object': {},
    })
    self.assertTrue(result.abort)
    self.assertIn('Could not find a user to block', result.error_plain)
    self.assertIn('Could not find a user to <a href="http://indiewebcamp.com/block">block</a>', result.error_html)

  def test_preview_with_media(self):
    preview = self.bs.preview_create(POST_AS_IMAGES['object'])
    self.assertEqual('<span class="verb">post</span>:', preview.description)
    self.assertEqual(
      f'My original post<br /><br /><img src="{html.escape(NEW_BLOB_URL)}" alt="my alt text" />',
      preview.content)

  def test_preview_with_media_list_object_types(self):
    preview = self.bs.preview_create({
      **POST_AS['object'],
      'objectType': ['note', 'place'],
      'attachments': [{
        'objectType': ['image', 'place'],
        'url': NEW_BLOB_URL,
        'displayName': 'my alt text',
      }],
    })
    self.assertEqual('<span class="verb">post</span>:', preview.description)
    self.assertEqual(
      f'My original post<br /><br /><img src="{html.escape(NEW_BLOB_URL)}" alt="my alt text" />',
      preview.content)

  def test_preview_with_media_sanitizes_html(self):
    preview = self.bs.preview_create({
      **POST_AS['object'],
      'image': [{
        'url': NEW_BLOB_URL,
        'displayName': 'alt <script>alert("xss")</script> text',
      }],
    })
    self.assertIn('alt text', preview.content)
    self.assertNotIn('<script>', preview.content)
    self.assertNotIn('alert', preview.content)

  @patch.object(util.session, 'post',
                return_value=requests_response({'blob': NEW_BLOB}))
  def test_upload_file(self, mock_post):
    cid = NEW_BLOB['ref']['$link']
    self.assert_equals({
      'id': cid,
      'url': f'https://bsky.social/xrpc/com.atproto.sync.getBlob?did=did:dy:d&cid={cid}',
      'mimeType': 'image/jpeg',
      'size': 154296,
    }, self.bs.upload_file(b'pic data', 'image/jpeg', alt='a pic'))

    mock_post.assert_called_once_with(
      'https://bsky.social/xrpc/com.atproto.repo.uploadBlob',
      json=None, data=b'pic data', auth=None, headers={
        'Authorization': 'Bearer towkin',
        'Content-Type': 'image/jpeg',
        'User-Agent': util.user_agent,
      })

  @patch.object(util.session, 'post',
                return_value=requests_response({'blob': NEW_BLOB}))
  def test_upload_file_dimensions(self, mock_post):
    image_path = os.path.join(os.path.dirname(__file__), 'testdata/image.jpg')
    with open(image_path, 'rb') as f:
      image = f.read()

    cid = NEW_BLOB['ref']['$link']
    for data in image, BytesIO(image):
      with self.subTest(type=type(data)):
        mock_post.reset_mock()
        self.assert_equals({
          'id': cid,
          'url': f'https://bsky.social/xrpc/com.atproto.sync.getBlob?did=did:dy:d&cid={cid}',
          'mimeType': 'image/jpeg',
          'size': 154296,
          'width': 480,
          'height': 640,
        }, self.bs.upload_file(data, 'image/jpeg'))
        self.assertEqual(image, mock_post.call_args.kwargs['data'])

  @patch.object(bluesky, 'MAX_MEDIA_SIZE_BYTES', new=8)
  @patch.object(util.session, 'post',
                return_value=requests_response({'blob': NEW_BLOB}))
  @patch.object(util.session, 'get', return_value=requests_response(
    b'pic data', headers={'Content-Type': 'image/jpeg'}))
  def test_upload_media_at_max_size(self, _, mock_post):
    self.assert_equals(
      ({NEW_BLOB_URL: NEW_BLOB}, {}),
      self.bs.upload_media([{'objectType': 'image', 'url': NEW_BLOB_URL}]))
    self.assertEqual(b'pic data', mock_post.call_args.kwargs['data'])

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_with_too_big_image(self, mock_get, mock_post):
    max_size = LEXRPC.defs['app.bsky.embed.images#image']['properties']['image']['maxSize']
    mock_get.return_value = requests_response(
      b'x' * (max_size + 1), headers={'Content-Type': 'image/jpeg'})

    with self.assertRaises(ValueError):
      self.bs.create(POST_AS_IMAGES['object'])

    mock_post.assert_not_called()

  @patch.object(bluesky, 'MAX_MEDIA_SIZE_BYTES', new=7)
  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get', return_value=requests_response(
    b'pic data', headers={'Content-Type': 'image/jpeg'}))
  def test_upload_media_max_size_over_global_max(self, _, mock_post):
    with self.assertRaises(ValueError):
      self.bs.upload_media([{'objectType': 'image', 'url': NEW_BLOB_URL}],
                           max_size=100)

    mock_post.assert_not_called()

  @patch.object(arroba.util.MediaInfo, 'parse', side_effect=RuntimeError('foo'))
  @patch.object(util.session, 'post',
                return_value=requests_response({'blob': NEW_BLOB}))
  @patch.object(util.session, 'get', return_value=requests_response(
    'pic data', headers={'Content-Type': 'image/jpeg'}))
  def test_upload_media_unparseable(self, *_):
    self.assert_equals(
      ({NEW_BLOB_URL: NEW_BLOB}, {}),
      self.bs.upload_media([{'objectType': 'image', 'url': NEW_BLOB_URL}]))

  @patch.object(util.session, 'post', return_value=requests_response(
    {'error': 'BlobTooLarge'}, status=413))
  def test_upload_file_error(self, _):
    with self.assertRaises(requests.HTTPError):
      self.bs.upload_file(b'pic data', 'image/jpeg')

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_with_media(self, mock_get, mock_post):
    image_path = os.path.join(os.path.dirname(__file__), 'testdata/image.jpg')
    with open(image_path, 'rb') as f:
        mock_get.return_value = requests_response(
          f.read(), headers={'Content-Type': 'image/jpeg'})

    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.side_effect = [
      requests_response({'blob': NEW_BLOB}),
      requests_response({'uri': at_uri, 'cid': 'sydddddd'}),
    ]

    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(POST_AS_IMAGES['object']).content)

    mock_get.assert_called_with(NEW_BLOB_URL, stream=True, timeout=HTTP_TIMEOUT,
                                headers={'User-Agent': util.user_agent})
    mock_post.assert_any_call(
      'https://bsky.social/xrpc/com.atproto.repo.uploadBlob',
      json=None, data=ANY, auth=None, headers={
        'Authorization': 'Bearer towkin',
        'Content-Type': 'image/jpeg',
        'User-Agent': util.user_agent,
      })
    # lexrpc.Client passes a BytesIO as data. sadly requests reads from that
    # buffer and then closes it, so we can't check its contents.
    # self.assertEqual(b'pic data', repr(mock_post.call_args_list[0][1]['data']))

    expected = copy.deepcopy(POST_BSKY_IMAGES)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    expected['embed']['images'][0]['aspectRatio'] = {
      'width': 480,
      'height': 640
    }
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  @patch.object(util.session, 'get')
  def test_create_with_blobs(self, mock_get, mock_post):
    self.assert_equals({
      'id': 'at://did:plc:me/app.bsky.feed.post/abc123',
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(POST_AS_IMAGES['object'],
                      blobs={NEW_BLOB_URL: NEW_BLOB}).content)

    mock_get.assert_not_called()
    self.assertEqual(1, mock_post.call_count)

    expected = copy.deepcopy(POST_BSKY_IMAGES)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    mock_post.assert_called_once()
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:dy:d/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  @patch.object(util.session, 'get')
  def test_update_with_blobs(self, mock_get, mock_post):
    self.assert_equals({
      'id': 'at://did:dy:d/app.bsky.feed.post/abc123',
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.update({
      **POST_AS_IMAGES['object'],
      'id': 'at://did:dy:d/app.bsky.feed.post/abc123',
    }, blobs={NEW_BLOB_URL: NEW_BLOB}).content)

    mock_get.assert_not_called()

    expected = copy.deepcopy(POST_BSKY_IMAGES)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    mock_post.assert_called_once()
    self.assert_call(mock_post, 'com.atproto.repo.putRecord', json={
      'repo': 'did:dy:d',
      'collection': 'app.bsky.feed.post',
      'rkey': 'abc123',
      'record': expected,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  @patch.object(util.session, 'get')
  def test_create_with_video_blobs(self, mock_get, mock_post):
    video_blob = {**NEW_BLOB, 'mimeType': 'video/mp4'}
    self.assert_equals({
      'id': 'at://did:plc:me/app.bsky.feed.post/abc123',
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(POST_AS_VIDEO['object'],
                      blobs={NEW_BLOB_URL: video_blob}).content)

    mock_get.assert_not_called()
    self.assertEqual(1, mock_post.call_count)

    expected = copy.deepcopy(POST_BSKY_VIDEO)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']

    mock_post.assert_called_once()
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  def test_create_video_without_text(self, mock_post):
    video_blob = {**NEW_BLOB, 'mimeType': 'video/mp4'}
    obj = {
      **POST_AS_VIDEO['object'],
      'content': '',
    }
    self.assert_equals({
      'id': 'at://did:plc:me/app.bsky.feed.post/abc123',
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(obj, blobs={NEW_BLOB_URL: video_blob}).content)

    expected = copy.deepcopy(POST_BSKY_VIDEO)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    expected['text'] = ''

    mock_post.assert_called_once()
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_with_non_image_media(self, mock_get, mock_post):
    mock_get.return_value = requests_response(
      b'something', headers={'Content-Type': 'video/mpeg'})

    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.side_effect = [
      requests_response({'blob': NEW_BLOB}),
      requests_response({'uri': at_uri, 'cid': 'sydddddd'}),
    ]

    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(POST_AS_IMAGES['object']).content)

    mock_get.assert_called_with(NEW_BLOB_URL, stream=True, timeout=HTTP_TIMEOUT,
                                headers={'User-Agent': util.user_agent})
    mock_post.assert_any_call(
      'https://bsky.social/xrpc/com.atproto.repo.uploadBlob',
      json=None, data=ANY, auth=None, headers={
        'Authorization': 'Bearer towkin',
        'Content-Type': 'video/mpeg',
        'User-Agent': util.user_agent,
      })
    # lexrpc.Client passes a BytesIO as data. sadly requests reads from that
    # buffer and then closes it, so we can't check its contents.
    # self.assertEqual(b'pic data', repr(mock_post.call_args_list[0][1]['data']))

    expected = copy.deepcopy(POST_BSKY_IMAGES)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get')
  def test_create_with_link_attachment_with_image(self, mock_get, mock_post):
    mock_get.return_value = requests_response(
      b'pic', headers={'Content-Type': 'image/jpeg'})

    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.side_effect = [
      requests_response({'blob': NEW_BLOB}),
      requests_response({'uri': at_uri, 'cid': 'sydddddd'}),
    ]

    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(POST_AS_EMBED_IMAGE).content)

    mock_get.assert_called_with(NEW_BLOB_URL, stream=True, timeout=HTTP_TIMEOUT,
                                headers={'User-Agent': util.user_agent})

    expected = copy.deepcopy(POST_BSKY_EMBED)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']
    expected['embed']['external']['thumb'] = NEW_BLOB
    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': expected,
    })

  @patch.object(util.session, 'post', return_value=requests_response({
    'uri': 'at://did:plc:me/app.bsky.feed.post/abc123',
    'cid': 'sydddddd',
  }))
  @patch.object(util.session, 'get')
  def test_create_with_link_attachment_with_too_big_image(self, mock_get, mock_post):
    expected = copy.deepcopy(POST_BSKY_EMBED)
    del expected['fooOriginalText']
    del expected['fooOriginalUrl']

    max_size = LEXRPC.defs['app.bsky.embed.external#external']['properties']['thumb']['maxSize']
    for resp in (
        requests_response(status=404),
        requests_response(b'x' * (max_size + 1),
                          headers={'Content-Type': 'image/jpeg'}),
    ):
      with self.subTest(status=resp.status_code):
        mock_get.return_value = resp
        mock_post.reset_mock()

        self.bs.create(POST_AS_EMBED_IMAGE)

        # no uploadBlob, and the embed has no thumb
        mock_get.assert_called_with(NEW_BLOB_URL, stream=True,
                                    timeout=HTTP_TIMEOUT,
                                    headers={'User-Agent': util.user_agent})
        mock_post.assert_called_once()
        self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
          'repo': self.bs.did,
          'collection': 'app.bsky.feed.post',
          'record': expected,
        })

  @patch.object(util.session, 'post')
  def test_preview_with_too_many_media(self, mock_post):
    max_images = LEXRPC.defs['app.bsky.embed.images']['properties']['images']['maxLength']
    image_urls = [f'http://my/picture/{i}' for i in range(max_images + 1)]
    obj = {
      'objectType': 'note',
      'image': [{'url': url} for url in image_urls],
      # duplicate images to check that they're de-duped
      'attachments': [{'objectType': 'image', 'url': url} for url in image_urls],
    }

    preview = self.bs.preview_create(obj)
    self.assertEqual('<span class="verb">post</span>:', preview.description)
    self.assertEqual("""\
<br /><br />\
<img src="http://my/picture/0" alt="" /> \
&nbsp; <img src="http://my/picture/1" alt="" /> \
&nbsp; <img src="http://my/picture/2" alt="" /> \
&nbsp; <img src="http://my/picture/3" alt="" />""",
                     preview.content)

  @patch.object(util.session, 'post')
  def test_create_bookmark(self, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    activity = {
      'objectType': 'activity',
      'verb': 'post',
      # TODO: this is weird. why isn't this in the object? bug in microformats.py?
      'content': 'foo ☕ bar',
      'object': {
        'objectType': 'bookmark',
        'targetUrl': 'https://example.com/foo',
      }
    }
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create(activity).content)

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': {
        '$type': 'app.bsky.feed.post',
        'text': 'foo ☕ bar',  # TODO \n\nhttps://example.com/foo',
        'createdAt': '2022-01-02T03:04:05.000Z',
      },
      # TODO
      # 'facets': [{
      #   '$type': 'app.bsky.richtext.facet',
      #   'features': [{
      #     '$type': 'app.bsky.richtext.facet#link',
      #     'uri': 'https://example.com/foo',
      #   }],
      #   'index': {
      #     'byteStart': 13,
      #     'byteEnd': 36,
      #   },
      # }],
    })

  @patch.object(util.session, 'post')
  @patch.object(util.session, 'get', return_value=requests_response({'did': 'did:plc:foo'}))
  def test_create_mention(self, _, mock_post):
    at_uri = 'at://did:plc:me/app.bsky.feed.post/abc123'
    mock_post.return_value = requests_response({
      'uri': at_uri,
      'cid': 'sydddddd',
    })

    content = 'foo <a href="https://bsky.app/profile/you.com">@you.com</a> bar'
    self.assert_equals({
      'id': at_uri,
      'url': 'https://bsky.app/profile/handull/post/abc123',
    }, self.bs.create({
      'objectType': 'note',
      'content': content,
    }).content)

    self.assert_call(mock_post, 'com.atproto.repo.createRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'record': {
        '$type': 'app.bsky.feed.post',
        'text': 'foo @you.com bar',
        'createdAt': '2022-01-02T03:04:05.000Z',
        'facets': [{
          '$type': 'app.bsky.richtext.facet',
          'features': [{
            '$type': 'app.bsky.richtext.facet#mention',
            'did': 'did:plc:foo',
          }],
          'index': {
            'byteStart': 4,
            'byteEnd': 12,
          },
        }],
      },
    })

  @patch.object(util.session, 'post')
  def test_delete(self, mock_post):
    mock_post.return_value = requests_response({})

    got = self.bs.delete('at://did:dy:d/app.bsky.feed.post/abc123')
    self.assert_call(mock_post, 'com.atproto.repo.deleteRecord', json={
      'repo': self.bs.did,
      'collection': 'app.bsky.feed.post',
      'rkey': 'abc123',
    })

  def test_preview_delete(self):
    got = self.bs.preview_delete('at://did:dy:d/app.bsky.feed.post/abc123')
    self.assertIn('<span class="verb">delete</span> <a href="https://bsky.app/profile/did:dy:d/post/abc123">this</a>.', got.description)
    self.assertIsNone(got.error_plain)
    self.assertIsNone(got.error_html)
