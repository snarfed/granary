"""Unit tests for farcaster.py."""
from datetime import datetime, timezone
import logging
from unittest.mock import Mock, patch

from blake3 import blake3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from google.protobuf import text_format
import grpc
import requests
from webutil import testutil, util

from ..farcaster import (
  BLAKE3_HASH_LENGTH_BYTES,
  Farcaster,
  farcaster_uri_to_web_url,
  FARCASTER_EPOCH,
  from_as1,
  hash_and_sign,
  hash_for,
  to_as1,
  uri,
  verify,
  web_url_to_farcaster_uri,
)
from ..generated.farcaster import message_pb2
from ..generated.farcaster.message_pb2 import (
  HASH_SCHEME_BLAKE3,
  MessageData,
  REACTION_TYPE_LIKE,
  SIGNATURE_SCHEME_ED25519,
  SIGNATURE_SCHEME_EIP712,
)
from ..generated.farcaster.request_response_pb2 import (
  FidRequest,
  MessagesResponse,
  ReactionsByFidRequest,
  UsernameProofRequest,
)
from ..generated.farcaster.username_proof_pb2 import UserNameProof

PRIVKEY = Ed25519PrivateKey.generate()
PUBKEY = PRIVKEY.public_key()

logger = logging.getLogger(__name__)


def message(data_text, fid=123):
  """Generates a Message with data, data_bytes, hash, and signature."""
  msg = text_format.Parse(f"""
data {{
  fid: {fid}
  timestamp: {testutil.NOW_SECONDS - FARCASTER_EPOCH}
  network: FARCASTER_NETWORK_MAINNET
}}
""", message_pb2.Message())
  text_format.Merge(data_text, msg.data)

  msg.data_bytes = msg.data.SerializeToString()
  msg.hash = blake3(msg.data_bytes).digest()[:BLAKE3_HASH_LENGTH_BYTES]
  msg.hash_scheme = HASH_SCHEME_BLAKE3

  return msg


def user_data_message(fid, user_data_type, value):
  escaped = (value.replace('\\', '\\\\').replace('"', '\\"')
             .replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))
  return message(f"""
fid: {fid}
timestamp: {testutil.NOW_SECONDS - FARCASTER_EPOCH}
network: FARCASTER_NETWORK_MAINNET
type: MESSAGE_TYPE_USER_DATA_ADD
user_data_body {{
  type: {user_data_type}
  value: "{escaped}"
}}
""")


class FarcasterTest(testutil.TestCase):

  def setUp(self):
    super().setUp()
    Farcaster.get_fid.cache_clear()

  def test_cast(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hello Farcaster!"
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Hello Farcaster!',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_to_as1_cast_with_hash(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hello Farcaster!"
}
""")
    self.assertEqual({
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Hello Farcaster!',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
    }, to_as1(msg))

  def test_cast_with_mentions(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hey !"
  mentions: 456
  mentions_positions: 4
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Hey @456!',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 4,
        'length': 4,
      }],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_to_as1_cast_with_multiple_mentions_non_ascii_text(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "\\303\\251 ,  !"
  mentions: 456
  mentions: 789
  mentions_positions: 3
  mentions_positions: 5
}
""")
    self.assertEqual({
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'é @456, @789 !',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 2,
        'length': 4,
      }, {
        'objectType': 'mention',
        'url': 'farcaster://789',
        'startIndex': 8,
        'length': 4,
      }],
    }, to_as1(msg))

  def test_cast_with_image_embed(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Check this out"
  embeds {
    url: "https://example.com/image.jpg"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Check this out',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'image': ['https://example.com/image.jpg'],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_video_embed(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Watch this"
  embeds {
    url: "https://example.com/video.mp4"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Watch this',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'attachments': [{
        'objectType': 'video',
        'stream': {'url': 'https://example.com/video.mp4'},
      }],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_image_embed_no_extension(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  embeds {
    url: "https://imagedelivery.net/BXluQx4ige9GuW0Ia56BHw/abc123/original"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'image': ['https://imagedelivery.net/BXluQx4ige9GuW0Ia56BHw/abc123/original'],
    }
    self.assert_equals(obj, to_as1(msg),ignore=['author', 'published', 'url',
                                                'content', 'content_is_html'])
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_video_embed_hls(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  embeds {
    url: "https://stream.warpcast.com/v1/video/abc123/master.m3u8"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'attachments': [{
        'objectType': 'video',
        'stream': {'url': 'https://stream.warpcast.com/v1/video/abc123/master.m3u8'},
      }],
    }
    self.assert_equals(obj, to_as1(msg),ignore=['author', 'published', 'url',
                                                'content', 'content_is_html'])
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_link_embed(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Read this"
  embeds {
    url: "https://example.com/article"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Read this',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'attachments': [{
        'objectType': 'link',
        'url': 'https://example.com/article',
      }],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_cast_embed(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Quoting this"
  embeds {
    cast_id {
      fid: 789
      hash: "\\253\\315\\0224V"
    }
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Quoting this',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'attachments': [{
        'objectType': 'note',
        'id': 'farcaster://789/0xabcd123456',
        'author': 'farcaster://789',
      }],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_from_as1_quote_not_on_farcaster(self):
    self.assertEqual(message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Quoting this"
  embeds {
    url: "http://orig/post"
  }
}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'content': 'Quoting this',
      'published': '2022-01-02T03:04:05+00:00',
      'attachments': [{
        'objectType': 'note',
        'url': 'http://orig/post',
      }],
    }))

  def test_from_as1_quote_not_on_farcaster_max_embeds(self):
    images = [f'http://pic/{i}.jpg' for i in range(4)]
    msg = from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'content': 'Quoting this',
      'image': images,
      'attachments': [{
        'objectType': 'note',
        'url': 'http://orig/post',
      }],
    })
    self.assertEqual(images, [e.url for e in msg.data.cast_add_body.embeds])

  def test_from_as1_cast_post_activity(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hello Farcaster!"
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'post',
      'object': {
        'objectType': 'note',
        'id': f'farcaster://123/0x{msg.hash.hex()}',
        'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
        'author': 'farcaster://123',
        'content': 'Hello Farcaster!',
        'content_is_html': False,
        'published': '2022-01-02T03:04:05+00:00',
      },
    }
    self.assertEqual(msg, from_as1(obj))

  def test_cast_with_links(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "\\303\\251 , see https://foo.com/bar?x=y, baz.com/biff."
  mentions: 456
  mentions_positions: 3
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'é @456, see https://foo.com/bar?x=y, baz.com/biff.',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 2,
        'length': 4,
      }, {
        'objectType': 'article',
        'url': 'https://foo.com/bar?x=y',
        'displayName': 'https://foo.com/bar?x=y',
        'startIndex': 12,
        'length': 23,
      }, {
        'objectType': 'article',
        'url': 'http://baz.com/biff',
        'displayName': 'baz.com/biff',
        'startIndex': 37,
        'length': 12,
      }],
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_to_as1_cast_not_links(self):
    client = Mock()
    client.get_actor.return_value = {'username': 'foo-bar.com'}

    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hey , alice.eth uses node.js"
  mentions: 456
  mentions_positions: 4
}
""")
    obj = to_as1(msg, client=client)
    self.assertEqual('Hey @foo-bar.com, alice.eth uses node.js', obj['content'])
    self.assertEqual([{
      'objectType': 'mention',
      'url': 'farcaster://456',
      'startIndex': 4,
      'length': 12,
    }], obj['tags'])

  def test_reply(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Replying"
  parent_cast_id {
    fid: 456
    hash: "\\253\\315x\\220\\022"
  }
}
""")
    obj = {
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Replying',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'inReplyTo': 'farcaster://456/0xabcd789012',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_like_cast(self):
    msg = message("""
type: MESSAGE_TYPE_REACTION_ADD
reaction_body {
  type: REACTION_TYPE_LIKE
  target_cast_id {
    fid: 456
    hash: "\\357x\\220\\0224"
  }
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'like',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'actor': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'object': {
        'id': 'farcaster://456/0xef78901234',
        'author': 'farcaster://456',
      },
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_unlike(self):
    msg = message("""
type: MESSAGE_TYPE_REACTION_REMOVE
reaction_body {
  type: REACTION_TYPE_LIKE
  target_cast_id {
    fid: 456
    hash: "\\357x\\220\\0224"
  }
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'undo',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'actor': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'object': {
        'objectType': 'activity',
        'verb': 'like',
        'actor': 'farcaster://123',
        'object': {
          'id': 'farcaster://456/0xef78901234',
          'author': 'farcaster://456',
        },
      },
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_like_url_target(self):
    msg = message("""
type: MESSAGE_TYPE_REACTION_ADD
reaction_body {
  type: REACTION_TYPE_LIKE
  target_url: "https://example.com/post"
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'like',
      'id': 'farcaster://123/0xd0187582322f920c21528c4c146b32b2fb187ad3',
      'actor': 'farcaster://123',
      'object': 'https://example.com/post',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(msg, from_as1(obj))
    self.assertEqual(obj, to_as1(msg))

  def test_to_as1_like_no_target(self):
    # just check that it doesn't crash
    to_as1(message("""
type: MESSAGE_TYPE_REACTION_ADD
reaction_body {
  type: REACTION_TYPE_LIKE
}
"""))

  def test_recast(self):
    msg = message("""
type: MESSAGE_TYPE_REACTION_ADD
reaction_body {
  type: REACTION_TYPE_RECAST
  target_cast_id {
    fid: 456
    hash: "\\357x\\220\\0224"
  }
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'share',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'actor': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'object': {
        'id': 'farcaster://456/0xef78901234',
        'author': 'farcaster://456',
      },
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_unrecast(self):
    msg = message("""
type: MESSAGE_TYPE_REACTION_REMOVE
reaction_body {
  type: REACTION_TYPE_RECAST
  target_cast_id {
    fid: 456
    hash: "\\357x\\220\\0224"
  }
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'undo',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'actor': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'object': {
        'objectType': 'activity',
        'verb': 'share',
        'actor': 'farcaster://123',
        'object': {
          'id': 'farcaster://456/0xef78901234',
          'author': 'farcaster://456',
        },
      },
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_from_as1_article(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Long form content here"
}
""")
    obj = {
      'objectType': 'article',
      'author': 'farcaster://123',
      'content': 'Long form content here',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(msg, from_as1(obj))

  def test_from_as1_cast_type(self):
    # é is two bytes
    for text, type in (
      ('é' * 160, 'CAST'),
      ('é' * 160 + 'x', 'LONG_CAST'),
      ('é' * 512, 'LONG_CAST'),
    ):
      with self.subTest(length=len(text.encode())):
        self.assertEqual(message(f"""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {{
  text: "{text}"
  type: {type}
}}
"""), from_as1({
          'objectType': 'note',
          'author': 'farcaster://123',
          'content': text,
          'published': '2022-01-02T03:04:05+00:00',
          'url': 'http://my.org/post',
        }))

  def test_from_as1_cast_truncate(self):
    self.assertEqual(message(f"""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {{
  text: "{'é ' * 333}é… http://my.org/post"
  type: LONG_CAST
}}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'content': 'é ' * 400,
      'published': '2022-01-02T03:04:05+00:00',
      'url': 'http://my.org/post',
    }))

  def test_from_as1_cast_truncate_drops_mentions(self):
    self.assertEqual(message(f"""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {{
  text: "é  {'é ' * 328}@bob… http://my.org/post"
  mentions: 456
  mentions_positions: 3
  type: LONG_CAST
}}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      # truncated in the middle of @bob evelyn
      'content': 'é @alice ' + 'é ' * 328 + '@bob evelyn @frank' + ' é' * 20,
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'url': 'http://my.org/post',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 2,
        'length': 6,
      }, {
        'objectType': 'mention',
        'url': 'farcaster://789',
        'startIndex': 665,
        'length': 11,
      }, {
        'objectType': 'mention',
        'url': 'farcaster://321',
        'startIndex': 677,
        'length': 6,
      }],
    }))

  def test_from_as1_cast_type_excludes_mention_text(self):
    self.assertEqual(message(f"""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {{
  text: "{'é' * 158} "
  mentions: 456
  mentions_positions: 317
}}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'content': 'é' * 158 + ' @alice',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 159,
        'length': 6,
      }],
    }))

  def test_follow(self):
    msg = message("""
type: MESSAGE_TYPE_LINK_ADD
link_body {
  type: "follow"
  target_fid: 456
  displayTimestamp: 31633445
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'follow',
      'actor': 'farcaster://123',
      'object': 'farcaster://456',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_unfollow(self):
    msg = message("""
type: MESSAGE_TYPE_LINK_REMOVE
link_body {
  type: "follow"
  target_fid: 456
  displayTimestamp: 31633445
}
""")
    obj = {
      'actor': 'farcaster://123',
      'objectType': 'activity',
      'verb': 'undo',
      'object': {
        'objectType': 'activity',
        'verb': 'follow',
        'actor': 'farcaster://123',
        'object': 'farcaster://456',
      },
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_block(self):
    msg = message("""
type: MESSAGE_TYPE_LINK_ADD
link_body {
  type: "block"
  target_fid: 456
  displayTimestamp: 31633445
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'block',
      'actor': 'farcaster://123',
      'object': 'farcaster://456',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_unblock(self):
    msg = message("""
type: MESSAGE_TYPE_LINK_REMOVE
link_body {
  type: "block"
  target_fid: 456
  displayTimestamp: 31633445
}
""")
    obj = {
      'actor': 'farcaster://123',
      'objectType': 'activity',
      'verb': 'undo',
      'object': {
        'objectType': 'activity',
        'verb': 'block',
        'actor': 'farcaster://123',
        'object': 'farcaster://456',
      },
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_delete(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_REMOVE
cast_remove_body {
  target_hash: "\\xab\\xcd\\x12\\x34"
}
""")
    obj = {
      'objectType': 'activity',
      'verb': 'delete',
      'actor': 'farcaster://123',
      'object': 'farcaster://123/0xabcd1234',
      'published': '2022-01-02T03:04:05+00:00',
    }
    self.assertEqual(obj, to_as1(msg))
    self.assertEqual(msg, from_as1(obj))

  def test_to_as1_empty(self):
    self.assertEqual({}, to_as1(None))
    self.assertEqual({}, to_as1('not a message'))

  def test_to_as1_actor_minimal(self):
    resp = MessagesResponse(
      messages=[user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice')])

    self.assertEqual({
      'objectType': 'person',
      'id': 'farcaster://456',
      'url': 'https://farcaster.xyz/~/profiles/456',
      'displayName': 'Alice',
    }, to_as1(resp))

  def test_to_as1_actor(self):
    resp = MessagesResponse(
      messages=[
        user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice'),
        user_data_message(456, 'USER_DATA_TYPE_USERNAME', 'alice'),
        user_data_message(456, 'USER_DATA_TYPE_BIO', 'Hello world'),
        user_data_message(456, 'USER_DATA_TYPE_PFP', 'https://example.com/alice.jpg'),
        user_data_message(456, 'USER_DATA_TYPE_BANNER', 'https://example.com/ban.jpg'),
        user_data_message(456, 'USER_DATA_TYPE_URL', 'https://alice.com/'),
      ],
    )
    self.assertEqual({
      'objectType': 'person',
      'id': 'farcaster://456',
      'url': 'https://alice.com/',
      'urls': [
        'https://alice.com/',
        'https://farcaster.xyz/~/profiles/456',
      ],
      'username': 'alice',
      'displayName': 'Alice',
      'summary': 'Hello world',
      'image': [
        'https://example.com/alice.jpg',
        {'objectType': 'featured', 'url': 'https://example.com/ban.jpg'},
      ],
    }, to_as1(resp))

  def test_from_as1_actor(self):
    self.assertEqual([
      user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice'),
      user_data_message(456, 'USER_DATA_TYPE_USERNAME', 'alice'),
      user_data_message(456, 'USER_DATA_TYPE_BIO', 'Hello world'),
      user_data_message(456, 'USER_DATA_TYPE_PFP', 'https://example.com/alice.jpg'),
      user_data_message(456, 'USER_DATA_TYPE_BANNER', 'https://example.com/ban.jpg'),
      user_data_message(456, 'USER_DATA_TYPE_URL', 'https://alice.com/'),
    ], from_as1({
      'objectType': 'person',
      'id': 'farcaster://456',
      'displayName': 'Alice',
      'username': 'alice',
      'summary': 'Hello world',
      'image': [
        'https://example.com/alice.jpg',
        {'objectType': 'featured', 'url': 'https://example.com/ban.jpg'},
      ],
      'url': 'https://alice.com/',
      # should be ignored
      'published': '2018-05-06T07:08:09+00:00',
    }))

  def test_from_as1_actor_username_override(self):
    self.assertEqual([
      user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice'),
      user_data_message(456, 'USER_DATA_TYPE_USERNAME', 'eve'),
    ], from_as1({
      'objectType': 'person',
      'id': 'farcaster://456',
      'displayName': 'Alice',
      'username': 'alice',
    }, username='eve'))

  def test_from_as1_actor_minimal(self):
    self.assertEqual([
      user_data_message(123, 'USER_DATA_TYPE_DISPLAY', 'Bob'),
    ], from_as1({
      'objectType': 'person',
      'id': 'farcaster://123',
      'displayName': 'Bob',
    }))

  def test_from_as1_actor_truncate(self):
    # é is two bytes
    for name, bio, expected_name, expected_bio in (
      ('é' * 16, 'é' * 128, 'é' * 16, 'é' * 128),
      ('é' * 17, 'é ' * 100, 'é' * 14 + '…', 'é ' * 83 + 'é…'),
    ):
      with self.subTest(name=name):
        self.assertEqual([
          user_data_message(456, 'USER_DATA_TYPE_DISPLAY', expected_name),
          user_data_message(456, 'USER_DATA_TYPE_BIO', expected_bio),
        ], from_as1({
          'objectType': 'person',
          'id': 'farcaster://456',
          'displayName': name,
          'summary': bio,
        }))

  def test_from_as1_data_bytes(self):
    self.assertEqual(message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hello Farcaster!"
}"""), from_as1({
  'objectType': 'note',
  'author': 'farcaster://123',
  'content': 'Hello Farcaster!',
  'content_is_html': False,
  'published': '2022-01-02T03:04:05+00:00',
}))

  def test_from_as1_html_link_mention_hashtag(self):
    self.assertEqual(message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "foo bar  #news"
  mentions: 456
  mentions_positions: 8
}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'content': 'foo <a href="https://example.com">bar</a> @alice #news',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'displayName': 'alice',
      }, {
        'objectType': 'hashtag',
        'displayName': 'news',
      }],
    }))

  def test_from_as1_list_object_types(self):
    self.assertEqual(message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "foo  #news"
  mentions: 456
  mentions_positions: 4
}
"""), from_as1({
      'objectType': ['note', 'place'],
      'author': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'content': 'foo @alice #news',
      'tags': [{
        'objectType': ['mention', 'person'],
        'url': 'farcaster://456',
        'displayName': 'alice',
      }, {
        'objectType': ['hashtag'],
        'displayName': 'news',
      }],
    }))

    self.assertEqual([
      user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice'),
      user_data_message(456, 'USER_DATA_TYPE_BANNER', 'https://example.com/ban.jpg'),
    ], from_as1({
      'objectType': ['person', 'place'],
      'id': 'farcaster://456',
      'displayName': 'Alice',
      'image': [{'objectType': ['featured'], 'url': 'https://example.com/ban.jpg'}],
    }))

  def test_from_as1_plain_text_url_mention_hashtag(self):
    self.assertEqual(message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "foo  #news https://example.com"
  mentions: 456
  mentions_positions: 4
}
"""), from_as1({
      'objectType': 'note',
      'author': 'farcaster://123',
      'published': '2022-01-02T03:04:05+00:00',
      'content': 'foo @alice #news https://example.com',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'displayName': 'alice',
      }, {
        'objectType': 'hashtag',
        'displayName': 'news',
      }],
    }))

  def test_to_as1_deserializes_data_bytes(self):
    data = text_format.Parse("""
fid: 123
timestamp: 31633445
network: FARCASTER_NETWORK_MAINNET
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "From data_bytes!" }
""", MessageData())
    data_bytes = data.SerializeToString()
    hash_ = blake3(data_bytes).digest()[:20]
    msg = message_pb2.Message()
    msg.data_bytes = data_bytes
    msg.hash = hash_
    msg.hash_scheme = HASH_SCHEME_BLAKE3
    self.assertEqual({
      'objectType': 'note',
      'id': f'farcaster://123/0x{hash_.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{hash_.hex()}',
      'author': 'farcaster://123',
      'content': 'From data_bytes!',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
    }, to_as1(msg))

  def test_to_as1_data_bytes_overwrites_data(self):
    # data_bytes content should win over msg.data
    data = text_format.Parse("""
fid: 123
timestamp: 31633445
network: FARCASTER_NETWORK_MAINNET
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "From data_bytes!" }
""", MessageData())
    data_bytes = data.SerializeToString()
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "From msg.data!" }
""")
    msg.data_bytes = data_bytes
    msg.hash = blake3(data_bytes).digest()[:20]
    msg.hash_scheme = HASH_SCHEME_BLAKE3
    self.assertEqual('From data_bytes!', to_as1(msg)['content'])

  def test_hash_for(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    got = hash_for(msg)
    expected = blake3(msg.data_bytes).digest()[:BLAKE3_HASH_LENGTH_BYTES]
    self.assertEqual(expected, got)
    self.assertEqual(expected, msg.hash)
    self.assertEqual(HASH_SCHEME_BLAKE3, msg.hash_scheme)

  def test_hash_and_sign(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hello Farcaster!"
}
""")
    hash_and_sign(msg, PRIVKEY)

    self.assertEqual(HASH_SCHEME_BLAKE3, msg.hash_scheme)
    self.assertEqual(SIGNATURE_SCHEME_ED25519, msg.signature_scheme)
    self.assertEqual(msg.signer, PUBKEY.public_bytes(Encoding.Raw, PublicFormat.Raw))

    # these shouldn't raise
    Ed25519PublicKey.from_public_bytes(msg.signer).verify(msg.signature, msg.hash)
    verify(msg)

  def test_verify_hash_valid_data_only(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    hash_and_sign(msg, PRIVKEY)
    msg.ClearField('data_bytes')
    verify(msg)  # shouldn't raise

  def test_verify_hash_missing(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    hash_and_sign(msg, PRIVKEY)
    msg.ClearField('hash')

    with self.assertRaisesRegex(ValueError, 'Missing hash'):
      verify(msg)

  def test_verify_hash_mismatch(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    hash_and_sign(msg, PRIVKEY)
    msg.hash = b'\x00' * 20

    with self.assertRaisesRegex(ValueError, 'Hash mismatch'):
      verify(msg)

  def test_verify_hash_mismatch_data_only(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    hash_and_sign(msg, PRIVKEY)
    msg.hash = b'\x00' * 20
    msg.ClearField('data_bytes')

    with self.assertRaisesRegex(ValueError, 'Hash mismatch'):
      verify(msg)

  def test_verify_missing_signature(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")

    with self.assertRaisesRegex(ValueError, 'Missing hash or signature or signer'):
      verify(msg)

  def test_verify_unknown_signature_scheme(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    msg.signature_scheme = SIGNATURE_SCHEME_EIP712
    msg.signer = PUBKEY.public_bytes(Encoding.Raw, PublicFormat.Raw)
    msg.signature = PRIVKEY.sign(msg.hash)

    with self.assertRaisesRegex(ValueError, 'Unknown signature scheme'):
      verify(msg)

  def test_verify_bad_signature(self):
    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    msg.signature_scheme = SIGNATURE_SCHEME_ED25519
    msg.signer = PUBKEY.public_bytes(Encoding.Raw, PublicFormat.Raw)
    msg.signature = b'\x00' * 64

    with self.assertRaisesRegex(ValueError, 'Signature verification failed'):
      verify(msg)

  def test_uri(self):
    HASH = bytes.fromhex('abcd')
    for fid_or_username, hash, expected in [
        (123, None, 'farcaster://123'),
        (123, HASH, 'farcaster://123/0xabcd'),
        ('snarfed', None, 'farcaster://@snarfed'),
        ('snarfed', HASH, 'farcaster://@snarfed/0xabcd'),
    ]:
      with self.subTest(fid_or_username=fid_or_username):
        self.assertEqual(expected, uri(fid_or_username, hash=hash))

  def test_farcaster_uri_to_web_url(self):
    for uri, expected in [
        (None, None),
        ('', None),
        ('farcaster://123', 'https://farcaster.xyz/~/profiles/123'),
        ('farcaster://123/0xabcd', 'https://farcaster.xyz/~/conversations/0xabcd'),
        ('farcaster://@snarfed', 'https://farcaster.xyz/snarfed'),
        ('farcaster://@snarfed/0xabcd', 'https://farcaster.xyz/snarfed/0xabcd'),
    ]:
      with self.subTest(uri=uri):
        self.assertEqual(expected, farcaster_uri_to_web_url(uri))

    with self.assertRaises(ValueError):
      farcaster_uri_to_web_url('https://farcaster.xyz/~/profiles/123')

  def test_web_url_to_farcaster_uri(self):
    for url, kwargs, expected in [
        (None, {}, None),
        ('', {}, None),
        # tilde URLs
        ('https://farcaster.xyz/~/profiles/123', {}, 'farcaster://123'),
        ('https://farcaster.xyz/~/conversations/0xabcd', {}, None),
        # pretty URLs
        ('https://farcaster.xyz/snarfed', {}, 'farcaster://@snarfed'),
        ('https://farcaster.xyz/snarfed/0xd687db55', {},
         'farcaster://@snarfed/0xd687db55'),
        # query and fragment stripped
        ('https://farcaster.xyz/~/profiles/123?foo=bar', {}, 'farcaster://123'),
        ('https://farcaster.xyz/snarfed#foo', {}, 'farcaster://@snarfed'),
    ]:
      with self.subTest(url=url):
        self.assertEqual(expected, web_url_to_farcaster_uri(url, **kwargs))

    with self.assertRaises(ValueError):
      web_url_to_farcaster_uri('https://example.com/foo')

  @patch.object(util.session, 'get', return_value=testutil.requests_response({
    'result': {
      'casts': [{
        'hash': '0xef70f02104406ae17c7b310bff3137382140bbc7',
        'author': {'fid': 5818},
      }],
    },
  }))
  def test_web_url_to_farcaster_uri_remote(self, mock_get):
    self.assertEqual(
      'farcaster://5818/0xef70f02104406ae17c7b310bff3137382140bbc7',
      web_url_to_farcaster_uri('https://farcaster.xyz/adrienne/0xef70f021',
                               remote=True))
    self.assertEqual(
      'https://client.farcaster.xyz/v2/user-thread-casts?castHashPrefix=0xef70f021&username=adrienne',
      mock_get.call_args.args[0])

  @patch.object(util.session, 'get', return_value=testutil.requests_response({
    'result': {
      'casts': [{
        'hash': '0xaaaaaaaa00000000000000000000000000000000',
        'author': {'fid': 123},
      }, {
        'hash': '0xbbbbbbbb00000000000000000000000000000000',
        'author': {'fid': 123},
      }],
    },
  }))
  def test_web_url_to_farcaster_uri_remote_thread_reply(self, _):
    self.assertEqual(
      'farcaster://123/0xbbbbbbbb00000000000000000000000000000000',
      web_url_to_farcaster_uri('https://farcaster.xyz/alice/0xbbbbbbbb',
                               remote=True))

  @patch.object(util.session, 'get')
  def test_web_url_to_farcaster_uri_remote_no_fetch(self, mock_get):
    for url, expected in [
        ('https://farcaster.xyz/~/profiles/123', 'farcaster://123'),
        ('https://farcaster.xyz/~/conversations/0xabcd', None),
        ('https://farcaster.xyz/adrienne', 'farcaster://@adrienne'),
        ('https://farcaster.xyz/adrienne/0xef70f02104406ae17c7b310bff3137382140bbc7',
         'farcaster://@adrienne/0xef70f02104406ae17c7b310bff3137382140bbc7'),
    ]:
      with self.subTest(url=url):
        self.assertEqual(expected, web_url_to_farcaster_uri(url, remote=True))

    mock_get.assert_not_called()

  @patch.object(util.session, 'get', side_effect=[
    testutil.requests_response(status=500),
    testutil.requests_response({'result': {'casts': []}}),
    testutil.requests_response({'result': {'casts': [{
      'hash': '0x1234',
      'author': {'fid': 5818},
    }]}}),
    testutil.requests_response('not json'),
    requests.ConnectionError('foo'),
  ])
  def test_web_url_to_farcaster_uri_remote_fails(self, _):
    for _ in range(5):
      self.assertEqual(
        'farcaster://@adrienne/0xef70f021',
        web_url_to_farcaster_uri('https://farcaster.xyz/adrienne/0xef70f021',
                                 remote=True))


@patch('granary.farcaster.rpc_pb2_grpc.HubServiceStub')
class FarcasterClientTest(testutil.TestCase):
  """Tests for the Farcaster client class.

  We mock HubServiceStub directly instead of using grpcio-testing
  (https://grpc.github.io/grpc/python/grpc_testing.html). grpcio-testing
  requires two threads per RPC call — one to block on the stub call and one to
  dequeue it and send a response — which adds complexity without testing
  anything extra, since we're faking the server response either way.
  """

  def test_user_url(self, _):
    self.assertEqual('https://farcaster.xyz/~/profiles/123', Farcaster.user_url(123))

  def test_get_actor(self, mock_stub):
    mock_stub.return_value.GetUserDataByFid.return_value = \
      MessagesResponse(messages=[
        user_data_message(456, 'USER_DATA_TYPE_DISPLAY', 'Alice'),
        user_data_message(456, 'USER_DATA_TYPE_USERNAME', 'alice'),
        user_data_message(456, 'USER_DATA_TYPE_BIO', 'Hello world'),
        user_data_message(456, 'USER_DATA_TYPE_PFP', 'https://example.com/alice.jpg'),
        user_data_message(456, 'USER_DATA_TYPE_URL', 'https://alice.com/'),
      ])

    fc = Farcaster()
    self.assertEqual({
      'objectType': 'person',
      'id': 'farcaster://456',
      'url': 'https://alice.com/',
      'urls': [
        'https://alice.com/',
        'https://farcaster.xyz/~/profiles/456',
      ],
      'username': 'alice',
      'displayName': 'Alice',
      'summary': 'Hello world',
      'image': ['https://example.com/alice.jpg'],
    }, fc.get_actor(456))

    mock_stub.return_value.GetUserDataByFid.assert_called_once_with(
      FidRequest(fid=456))

  def test_to_as1_cast_with_mentions_client(self, mock_stub):
    mock_stub.return_value.GetUserDataByFid.return_value = \
      MessagesResponse(messages=[
        user_data_message(456, 'USER_DATA_TYPE_USERNAME', 'alice'),
      ])

    msg = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body {
  text: "Hey !"
  mentions: 456
  mentions_positions: 4
}
""")
    self.assertEqual({
      'objectType': 'note',
      'id': f'farcaster://123/0x{msg.hash.hex()}',
      'url': f'https://farcaster.xyz/~/conversations/0x{msg.hash.hex()}',
      'author': 'farcaster://123',
      'content': 'Hey @alice!',
      'content_is_html': False,
      'published': '2022-01-02T03:04:05+00:00',
      'tags': [{
        'objectType': 'mention',
        'url': 'farcaster://456',
        'startIndex': 4,
        'length': 6,
      }],
    }, to_as1(msg, client=Farcaster()))

    mock_stub.return_value.GetUserDataByFid.assert_called_once_with(
      FidRequest(fid=456))

  def test_get_fid(self, mock_stub):
    mock_stub.return_value.GetUsernameProof.return_value = \
      UserNameProof(fid=456, name=b'alice')

    fc = Farcaster()
    self.assertEqual(456, fc.get_fid('alice'))

    mock_stub.return_value.GetUsernameProof.assert_called_once_with(
      UsernameProofRequest(name=b'alice'))

  def test_get_fid_not_found(self, mock_stub):
    mock_stub.return_value.GetUsernameProof.return_value = UserNameProof()

    fc = Farcaster()
    self.assertIsNone(fc.get_fid('nope'))

  def test_get_fid_rpc_error(self, mock_stub):
    mock_stub.return_value.GetUsernameProof.side_effect = grpc.RpcError('boom')

    fc = Farcaster()
    self.assertIsNone(fc.get_fid('alice'))

  def test_get_activities_response_bad_user_id(self, mock_stub):
    fc = Farcaster()
    with self.assertRaisesRegex(ValueError, 'user_id must be a Farcaster FID'):
      fc.get_activities_response(user_id='not-an-int')

  def test_get_activities_response(self, mock_stub):
    cast = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hello!" }
""")
    mock_stub.return_value.GetCastsByFid.return_value = \
      MessagesResponse(messages=[cast])

    fc = Farcaster()
    resp = fc.get_activities_response(user_id='123')

    self.assertEqual({
      'startIndex': 0,
      'itemsPerPage': 1,
      'totalResults': 1,
      'filtered': False,
      'sorted': False,
      'updatedSince': False,
      'items': [{
        'objectType': 'activity',
        'verb': 'post',
        'actor': 'farcaster://123',
        'object': {
          'objectType': 'note',
          'id': f'farcaster://123/0x{cast.hash.hex()}',
          'url': f'https://farcaster.xyz/~/conversations/0x{cast.hash.hex()}',
          'author': 'farcaster://123',
          'content': 'Hello!',
          'content_is_html': False,
          'published': '2022-01-02T03:04:05+00:00',
        },
      }],
    }, resp)
    mock_stub.return_value.GetCastsByFid.assert_called_once_with(
      FidRequest(fid=123, reverse=True))

  def test_get_activities_response_count(self, mock_stub):
    mock_stub.return_value.GetCastsByFid.return_value = \
      MessagesResponse()

    fc = Farcaster()
    fc.get_activities_response(user_id='123', count=10)

    mock_stub.return_value.GetCastsByFid.assert_called_once_with(
      FidRequest(fid=123, page_size=10, reverse=True))

  def test_get_activities_response_fetch_likes(self, mock_stub):
    mock_stub.return_value.GetCastsByFid.return_value = \
      MessagesResponse()
    like = message("""
type: MESSAGE_TYPE_REACTION_ADD
reaction_body {
  type: REACTION_TYPE_LIKE
  target_cast_id { fid: 456  hash: "\\xab\\xcd" }
}
""")
    mock_stub.return_value.GetReactionsByFid.return_value = \
      MessagesResponse(messages=[like])

    fc = Farcaster('snap.chain')
    resp = fc.get_activities_response(user_id='123', fetch_likes=True)

    self.assertEqual([{
      'objectType': 'activity',
      'verb': 'like',
      'id': f'farcaster://123/0x{like.hash.hex()}',
      'actor': 'farcaster://123',
      'object': {
        'id': 'farcaster://456/0xabcd',
        'author': 'farcaster://456',
      },
      'published': '2022-01-02T03:04:05+00:00',
    }], resp['items'])
    mock_stub.return_value.GetReactionsByFid.assert_called_once_with(
      ReactionsByFidRequest(fid=123, reaction_type=REACTION_TYPE_LIKE, reverse=True))

  def test_get_activities_response_fetch_mentions(self, mock_stub):
    mention = message("""
type: MESSAGE_TYPE_CAST_ADD
cast_add_body { text: "Hey !"  mentions: 123  mentions_positions: 4 }
""")
    mock_stub.return_value.GetCastsByFid.return_value = \
      MessagesResponse()
    mock_stub.return_value.GetCastsByMention.return_value = \
      MessagesResponse(messages=[mention])

    fc = Farcaster()
    resp = fc.get_activities_response(user_id='123', fetch_mentions=True)

    self.assertEqual(1, len(resp['items']))
    self.assertEqual('Hey @123!', resp['items'][0]['object']['content'])
    mock_stub.return_value.GetCastsByMention.assert_called_once_with(
      FidRequest(fid=123, reverse=True))
