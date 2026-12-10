from typing import Generic, TypeVar

from ...extensions import db

ModelT = TypeVar("ModelT")


class BaseRepository(Generic[ModelT]):
    model: type[ModelT] = None  # override in subclass

    def get(self, id_):
        return db.session.get(self.model, id_)

    def get_or_404(self, id_):
        obj = self.get(id_)
        if obj is None:
            from flask import abort

            abort(404)
        return obj

    def all(self):
        return self.model.query.all()

    def add(self, obj: ModelT) -> ModelT:
        db.session.add(obj)
        return obj

    def delete(self, obj: ModelT) -> None:
        db.session.delete(obj)

    def commit(self) -> None:
        db.session.commit()
