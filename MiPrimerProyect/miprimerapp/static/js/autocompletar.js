/* Autocompletar para <select data-autocompletar>: sin librerías ni CDN.
 * Oculta el desplegable y muestra un campo de texto que filtra sus opciones mientras se escribe
 * (sin importar mayúsculas ni acentos; varias palabras = todas deben aparecer, en cualquier orden).
 * El <select> original sigue en el formulario, así que lo que se envía y valida el servidor no cambia. */
(function () {
	const normalizar = (t) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
	const MAXIMO = 10;

	function mejorar(select) {
		const opciones = [...select.options]
			.filter((o) => o.value)
			.map((o) => ({ valor: o.value, texto: o.textContent.trim(), clave: normalizar(o.textContent) }));

		const caja = document.createElement("div");
		caja.className = "autocompletar";
		const input = document.createElement("input");
		input.type = "text";
		input.id = select.id + "_buscar";
		input.autocomplete = "off";
		input.placeholder = select.dataset.autocompletar || "Escribí para buscar";
		input.setAttribute("role", "combobox");
		input.setAttribute("aria-autocomplete", "list");
		input.setAttribute("aria-expanded", "false");
		const lista = document.createElement("ul");
		lista.className = "autocompletar-lista";
		lista.id = select.id + "_opciones";
		lista.setAttribute("role", "listbox");
		lista.hidden = true;
		input.setAttribute("aria-controls", lista.id);

		select.hidden = true;
		select.parentNode.insertBefore(caja, select.nextSibling);
		caja.append(input, lista);
		const label = document.querySelector(`label[for="${select.id}"]`);
		if (label) label.htmlFor = input.id;

		const elegida = opciones.find((o) => o.valor === select.value);
		if (elegida) input.value = elegida.texto;

		let visibles = [];
		let activa = -1;

		function cerrar() {
			lista.hidden = true;
			input.setAttribute("aria-expanded", "false");
			activa = -1;
		}

		function marcar(i) {
			activa = i;
			[...lista.children].forEach((li, j) => li.classList.toggle("activa", j === i));
			const li = lista.children[i];
			if (li) {
				li.scrollIntoView({ block: "nearest" });
				input.setAttribute("aria-activedescendant", li.id);
			}
		}

		function elegir(o) {
			select.value = o.valor;
			input.value = o.texto;
			select.dispatchEvent(new Event("change", { bubbles: true }));
			cerrar();
		}

		function mostrar() {
			const palabras = normalizar(input.value).split(/\s+/).filter(Boolean);
			const coinciden = opciones.filter((o) => palabras.every((p) => o.clave.includes(p)));
			visibles = coinciden.slice(0, MAXIMO);
			lista.innerHTML = "";
			if (!visibles.length) {
				const li = document.createElement("li");
				li.className = "vacio";
				li.textContent = "No se encontraron resultados";
				lista.append(li);
			}
			visibles.forEach((o, i) => {
				const li = document.createElement("li");
				li.id = `${lista.id}_${i}`;
				li.setAttribute("role", "option");
				li.textContent = o.texto;
				li.addEventListener("mousedown", (e) => {
					e.preventDefault(); // que el campo no pierda el foco antes de elegir
					elegir(o);
				});
				lista.append(li);
			});
			if (coinciden.length > MAXIMO) {
				const li = document.createElement("li");
				li.className = "vacio";
				li.textContent = `y ${coinciden.length - MAXIMO} más: seguí escribiendo para acotar`;
				lista.append(li);
			}
			lista.hidden = false;
			input.setAttribute("aria-expanded", "true");
			marcar(visibles.length ? 0 : -1);
		}

		input.addEventListener("input", () => {
			select.value = ""; // hasta que se elija una opción, no hay cliente elegido
			mostrar();
		});
		input.addEventListener("focus", () => {
			input.select();
			mostrar();
		});
		input.addEventListener("keydown", (e) => {
			if (e.key === "ArrowDown" || e.key === "ArrowUp") {
				e.preventDefault();
				if (lista.hidden) return mostrar();
				const n = visibles.length;
				if (n) marcar((activa + (e.key === "ArrowDown" ? 1 : n - 1)) % n);
			} else if (e.key === "Enter") {
				if (!lista.hidden && visibles[activa]) {
					e.preventDefault(); // elegir, no enviar el formulario
					elegir(visibles[activa]);
				}
			} else if (e.key === "Escape") {
				cerrar();
			}
		});
		input.addEventListener("blur", () => {
			// Si escribió algo que coincide con un solo cliente, se toma ese; si no, queda sin elegir.
			if (!select.value && visibles.length === 1 && input.value.trim()) elegir(visibles[0]);
			else if (!select.value) input.value = input.value.trim() ? input.value : "";
			cerrar();
		});
	}

	document.querySelectorAll("select[data-autocompletar]").forEach(mejorar);
})();
