"""Manual continuity review. No route invokes generation or changes the manuscript."""
from flask import jsonify, request
from pydantic import ValidationError

from .. import novel_bp
from ...services import continuity
from ...utils.locale import t


@novel_bp.route('/project/<project_id>/continuity', methods=['GET', 'POST'])
@novel_bp.route('/project/<project_id>/continuity/<entry_id>', methods=['PUT', 'DELETE'])
@novel_bp.route('/project/<project_id>/continuity/<entry_id>/review', methods=['POST'])
def project_continuity(project_id, entry_id=None):
    try:
        if request.method in ('GET', 'HEAD'):
            data = continuity.overview(project_id)
        else:
            if request.method == 'DELETE':
                model = continuity.Change
            elif entry_id and request.method == 'POST':
                model = continuity.Review
            else:
                model = continuity.Fact
            change = model.model_validate(request.get_json(silent=True))
            data = continuity.change_entry(project_id, change, entry_id)
        return jsonify(success=True, data=data)
    except ValidationError:
        return jsonify(success=False, error=t('continuity.errors.invalid')), 400
    except continuity.ContinuityError as exc:
        return jsonify(success=False, error=t('continuity.errors.' + str(exc))), exc.status
