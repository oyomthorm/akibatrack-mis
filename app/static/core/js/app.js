document.querySelectorAll('.alert-dismissible').forEach(el => {
  setTimeout(() => el.classList.remove('show'), 5000);
});
