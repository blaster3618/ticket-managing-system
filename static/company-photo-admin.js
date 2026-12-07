document.addEventListener('DOMContentLoaded', () => {
    const preview = document.getElementById('company-photo-preview');
    const company = document.getElementById('id_company');
    if (!preview || !company) return;
    const picture = preview.querySelector('img');
    const status = preview.querySelector('.company-photo-status');
    const upload = document.getElementById('id_photo_upload');
    const remove = document.getElementById('id_remove_photo');
    picture.addEventListener('load', () => { picture.hidden = false; status.textContent = ''; });
    picture.addEventListener('error', () => { picture.hidden = true; status.textContent = 'No photo uploaded for this group.'; });
    const update = () => {
        if (remove && remove.checked) {
            picture.hidden = true;
            picture.removeAttribute('src');
            status.textContent = 'Current group photo will be removed on save.';
            return;
        }
        if (upload && upload.files && upload.files[0]) {
            status.textContent = 'Previewing selected group photo…';
            picture.src = URL.createObjectURL(upload.files[0]);
            return;
        }
        picture.hidden = true;
        if (!company.value) {
            picture.removeAttribute('src');
            status.textContent = 'Select a group to preview its photo.';
            return;
        }
        status.textContent = 'Loading group photo…';
        picture.src = preview.dataset.photoUrl.replace('/0/', `/${company.value}/`) + `?v=${Date.now()}`;
    };
    if (window.django && django.jQuery) django.jQuery(company).on('change', update);
    else company.addEventListener('change', update);
    if (upload) upload.addEventListener('change', update);
    if (remove) remove.addEventListener('change', update);
    update();
});
