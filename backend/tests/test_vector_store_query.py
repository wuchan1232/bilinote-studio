"""Local Chroma index with a counting embedding function; no model download."""
import tempfile
import unittest
from unittest.mock import patch

from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

from app.services import vector_store


class VectorStoreQueryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.embedded, self.fail = [], False

        case = self

        def embed(self, input):
            case.embedded.append(list(input))
            if case.fail:
                raise RuntimeError('model download failed')
            return [[float(text.count('甲') + 1), float(text.count('乙') + 1), float(len(text))] for text in input]

        for context in (patch.object(vector_store, 'VECTOR_DB_DIR', temp.name),
                        patch.object(DefaultEmbeddingFunction, '__call__', embed)):
            context.start()
            self.addCleanup(context.stop)
        self.manager = vector_store.VectorStoreManager()
        self.collection = self.manager._client.create_collection('note-1', metadata={'hnsw:space': 'cosine'})

    def fill(self):
        texts = {'meta': ['甲乙'], 'markdown': ['甲', '甲甲乙', '乙乙乙'], 'transcript': ['乙', '甲乙乙', '甲甲甲甲', '乙甲乙甲']}
        rows = [(kind, text) for kind, group in texts.items() for text in group]
        self.collection.add(documents=[text for _, text in rows], ids=[str(i) for i in range(len(rows))],
                            metadatas=[{'source_type': kind} for kind, _ in rows])
        self.embedded.clear()

    def test_empty_collection_never_loads_the_model(self):
        self.assertEqual(self.manager.query('note-1', '甲甲'), [])
        self.assertEqual(self.embedded, [])

    def test_question_is_embedded_once_with_the_results_of_a_text_query(self):
        self.fill()
        expected = []
        for kind, quota in (('meta', 1), ('markdown', 2), ('transcript', 3)):
            expected += self.manager._parse_results(self.collection.query(
                query_texts=['甲甲'], n_results=quota, where={'source_type': kind}))
        self.assertEqual(len(expected), 6)
        self.embedded.clear()
        self.assertEqual(self.manager.query('note-1', '甲甲'), expected)
        self.assertEqual(self.embedded, [['甲甲']])

    def test_embedding_failure_is_not_repeated(self):
        self.fill()
        self.fail = True
        self.assertEqual(self.manager.query('note-1', '甲甲'), [])
        self.assertEqual(len(self.embedded), 1)


if __name__ == '__main__':
    unittest.main()
