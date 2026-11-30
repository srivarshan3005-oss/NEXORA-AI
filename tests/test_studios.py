import csv, io, json, os
import pytest
from nexora import studios

@pytest.fixture
def uid(tmp_path, monkeypatch):
    monkeypatch.setenv('NEXORA_WORKSPACE', str(tmp_path))
    return 8101

def test_csv_upload_profile_and_export_are_real(uid):
    raw=b'name,score\nAda,10\nLin,20\nLin,20\n'
    item=studios.data_upload(uid,'scores.csv',raw)
    profile=studios.data_profile(uid,item['id'])
    assert profile['rows']==3
    assert profile['duplicates']==1
    score=next(x for x in profile['columns'] if x['name']=='score')
    assert score['mean']==pytest.approx(50/3)
    assert studios.data_export_csv(uid,item['id']).replace(b'\r\n',b'\n')==raw

def test_dataset_user_isolation(uid):
    item=studios.data_upload(uid,'x.csv',b'a\n1\n')
    with pytest.raises(FileNotFoundError): studios.data_profile(uid+1,item['id'])

def test_rejects_bad_extension_and_oversize(uid):
    with pytest.raises(ValueError): studios.data_upload(uid,'x.exe',b'x')
    with pytest.raises(ValueError): studios.data_upload(uid,'x.csv',b'x'*(studios.MAX_UPLOAD+1))

def test_website_project_edit_export_and_isolation(uid):
    p=studios.website_create(uid,'Demo',{'index.html':'<h1>Hi</h1>','styles.css':'h1{color:red}'})
    studios.website_write(uid,p['id'],'app.js','console.log("ok")')
    assert studios.website_get(uid,p['id'])['files_content']['app.js']=='console.log("ok")'
    import zipfile
    z=zipfile.ZipFile(io.BytesIO(studios.website_zip(uid,p['id'])))
    assert set(z.namelist())=={'index.html','styles.css','app.js'}
    with pytest.raises(FileNotFoundError): studios.website_get(uid+1,p['id'])

def test_website_path_traversal_rejected(uid):
    with pytest.raises(ValueError): studios.website_create(uid,'bad',{'../escape.txt':'no'})

def test_xlsx_upload_and_numeric_correlation(uid):
    openpyxl=pytest.importorskip('openpyxl')
    wb=openpyxl.Workbook(); ws=wb.active; ws.append(['x','y']); ws.append([1,2]); ws.append([2,4]); ws.append([3,6])
    b=io.BytesIO(); wb.save(b)
    item=studios.data_upload(uid,'values.xlsx',b.getvalue())
    p=studios.data_profile(uid,item['id'])
    assert p['rows']==3 and p['correlations']['x']['y']==pytest.approx(1.0)
