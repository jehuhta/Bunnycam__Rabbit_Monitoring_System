    const themeSelect=document.querySelector('#theme-select');
    themeSelect.value=document.documentElement.dataset.theme||'mauve';
    themeSelect.addEventListener('change',()=>{document.documentElement.dataset.theme=themeSelect.value;try{localStorage.setItem('bunnycam-theme',themeSelect.value)}catch(_){}});
